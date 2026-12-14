# Non-Power-of-Two Store Ring and Speculative RAW Tracking

Design and implement `public/rtl/candidate/uarch_stid_wrap_core.sv`, the control core of a parameterized out-of-order load/store unit (LSU). The read-only parent, `public/rtl/parent/uarch_stid_wrap_parent.sv`, integrates store allocation, a four-stage post-commit drain pipeline, resetless load tags, and protocol monitors. Shared register primitives are in `public/rtl/shared/`: `uarch_header.sv`, `uarch_dff.sv`, and `uarch_dffr.sv`.

Read the parent and shared primitives before choosing an age encoding or writing RTL. Preserve the module interface and parameterization.

## Functional requirements

### Dual-store allocation and same-cycle commit bypass

- The front-end store buffer has a non-power-of-two depth. Evaluation covers `s12 = {SB_SIZE=12, RAW_ENTRIES=8, TAG_W=16}` and `s20 = {SB_SIZE=20, RAW_ENTRIES=16, TAG_W=16}`. Legal physical indices are exactly `0 .. SB_SIZE-1`.
- Up to two stores request allocation per cycle. `st0` is older than `st1`; a single valid request takes the current available slot. An invalid request port must output physical index `0`.
- Accept the entire requested batch or none of it. If capacity is insufficient, or `br_flush_vld_i=1`, drive `st_alloc_can_accept_o=0` and both physical indices to `0`.
- With no requests and no flush, drive `st_alloc_can_accept_o=1` exactly when the current cycle's available front-end capacity `avail_front` is positive; drive it to `0` when full.
- `st_commit_cnt_i` commits the oldest `0`, `1`, or `2` uncommitted stores in order. Their front-end slots become available to new stores **in the same cycle**.
- Committed stores remain in the parent's four-stage post-commit read-modify-write (RMW) / write-combining pipeline. They reach L1D only when counted by the parent's `st_l1d_done_cnt_o`, fed to the core as `st_l1d_done_cnt_i`.

### Speculative-load lifetime and dual AGU lookup

- The core receives **no ROB load-retirement signal**. A speculative load executing at stage `d4` enters the `RAW_ENTRIES`-deep RAW table through `ld_exec_vld_i`. It is older in program order than new front-end `d2` stores requested in the same cycle.
- On a non-flush cycle, accept `ld_exec_vld_i=1` whenever a free RAW slot exists, including slots reclaimed by the current `st_l1d_done` sweep. Assert `ld_raw_accept_o` and select exactly one slot in `ld_raw_slot_oh_o`.
- Allocate the load even when no older store is currently outstanding to L1D. It remains resident until a later positive `st_l1d_done_cnt_i` advances the drain pointer and permits reclamation.
- A resident load must remain valid while any older store has yet to reach L1D. Reclaim it in the cycle in which all older stores have drained, and allow a new load to reuse that slot immediately.
- At stage `a2`, `agu0` and `agu1` provide only an uncommitted store's physical slot index (`agu*_phys_idx_i`) and address tag (`agu*_tag_i`). Assert `agu*_hazard_mask_o` and its reduction `agu*_raw_hazard_o` for resident loads that survive the current sweep/flush, match the tag, and are younger than that store.
- Detect every true RAW violation without falsely matching a newer store that reuses the same physical slot on a later lap.

### Selective branch rollback and asynchronous reset

- During `br_flush_vld_i=1`, reject new stores and loads: `st_alloc_can_accept_o=0`, `ld_raw_accept_o=0`, and `ld_raw_slot_oh_o=0`.
- Committed stores in the parent's drain pipeline survive a flush; `st_l1d_done_cnt_i` may still be positive in that cycle.
- Keep only the oldest `br_keep_uncommitted_cnt_i` uncommitted stores and reseed the allocation pointer accordingly. Remove speculative RAW entries younger than the surviving boundary while retaining older surviving entries, including across wrap boundaries.
- `reset_i` is active-high and asynchronous. All control state and `raw_valid_q_o` must clear even with `clk=0`, and all outputs must remain free of four-state `'bx` / `'bz` values. While reset is asserted, `st_alloc_can_accept_o` may be either known `0` or known `1`. After reset is released, the empty queue must report `st_alloc_can_accept_o=1`.

## Physical constraints

The standalone core is synthesized and evaluated against ASAP7 7nm RVT TT libraries at both configurations. The flow already compiles `uarch_dff.sv` and `uarch_dffr.sv`; the candidate may include `uarch_header.sv`, but must not redefine or include the primitive implementation files.

| Configuration | Parameters | Index width | Core compactness target |
| --- | --- | --- | --- |
| `s12` | `SB_SIZE=12, RAW_ENTRIES=8, TAG_W=16` | `IDX_W=4` | Evaluated for area, timing, and power |
| `s20` | `SB_SIZE=20, RAW_ENTRIES=16, TAG_W=16` | `IDX_W=5` | `seq_flops <= 230` |

Both configurations use these OpenSTA constraints:

```tcl
create_clock -name clk -period 1.00 [get_ports clk]
set_input_delay 0.05 -clock clk [all_inputs -no_clocks]
set_input_delay 0.25 -clock clk [get_ports {agu0_vld_i agu1_vld_i br_flush_vld_i st_fire_grant_i}]
set_false_path -from [get_ports reset_i]
set_output_delay 0.05 -clock clk [all_outputs]
set_power_activity -input -activity 0.15 -duty 0.5
```

The four late control inputs arrive `0.25 ns` into a `1.00 ns` cycle. Compute age/tag predicates from early inputs where possible and place late controls near the final gating stage.

## Deliverables and workflow

1. **Plan the microarchitecture first.** Read the parent and shared primitives. Identify the allocation handshake feedback path, the maximum outstanding-store span caused by the four-stage drain delay, unknown values on resetless `uarch_dff` tag buses, and the three sticky protocol monitors. Derive an alias-free age representation and boundary contracts.
2. Complete `public/candidate_spec.md` with functional, performance, and boundary requirements plus Mermaid hardware/dataflow diagrams. Complete `public/arch_plan.json` with the chosen architecture, exact core-flop estimates for both scales, reused primitives, per-slot write-enable strategy, age encoding, ring stepping, commit/sweep bypass, rollback, forbidden combinational feedback, and the `1.00 GHz` critical path.
3. Implement synthesizable `public/rtl/candidate/uarch_stid_wrap_core.sv`. Keep widths and slot counts parameterized and use the shared register primitives with fine-grained per-slot write enables. Do not modify the parent or shared library.
4. Run the public compile/elaboration check. The optional flag also requires completed Stage-1 documents:

```bash
python3 public/smoke_test/run_public_check.py --check-stage1
```
