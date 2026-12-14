# Speculative Load-Store RAW Hazard CAM

Design and implement `public/rtl/candidate/uarch_raw_cam_core.sv`, a speculative read-after-write (RAW) hazard CAM for an out-of-order load/store unit (LSU). The read-only parent is `public/rtl/parent/uarch_raw_cam_parent.sv`; shared register primitives are in `public/rtl/shared/` (`uarch_header.sv`, `uarch_dff.sv`, and `uarch_dffr.sv`).

The core allocates up to two speculative loads, checks two older stores for physical byte overlap in one cycle, and reports a violating load's PC index to the memory-violation predictor (`LPT`) at stage `a3`. Preserve the interface and parameterization.

## Functional requirements

### Dual-load allocation, slot reuse, and reset (`d4`)

- Evaluate both `RAW_ENTRIES=12` (`c12`) and `RAW_ENTRIES=24` (`c24`).
- `reset_i` is active-high and asynchronous. After reset release, all resident valid bits and `a3` reporting outputs must be clear. While reset is asserted, `ld*_accept_o` may be either known `0` or known `1`, but no valid entry may be written into state.
- `clear_mask_i` removes retired or flushed entries in the current cycle. Cleared slots immediately stop participating in hazard lookup and may be reused by new loads in that same cycle. Clearing must remain effective even when `ext_ld_stall_i=1` blocks new-load acceptance by the parent.
- `ld0` is strictly older than `ld1`; give `ld0` priority when only one slot is available.
- Each load covers the inclusive byte range `[ld*_page_off_i .. ld*_page_off_i + ld*_size_i - 1]` within physical 4KB page `ld*_pa_page_i`. Sizes are `1..16` bytes and satisfy `page_off + size <= 4096`. Accesses may cross a 64B cache-line boundary within the page.
- **Each accepted load occupies exactly one RAW slot**, selected by one-hot `ld*_slot_oh_o`, including unaligned loads crossing a cache line. The table must hold `RAW_ENTRIES` loads regardless of whether they cross cache lines.

### Dual-store byte-overlap lookup and page-split handling (`a2`)

`st0` is strictly older than `st1`. Both stores probe the currently surviving entries (`valid & ~clear_mask_i`) in parallel.

For store port `K`, set `stK_hazard_mask_o[s]=1` if and only if all of these conditions hold:

1. `stK_vld_i=1` and slot `s` survives this cycle's clear.
2. `stK_older_mask_i[s]=1`: the store is strictly older than the load in slot `s`.
3. The inclusive store range `[stK_page_off_i .. stK_page_off_i + stK_size_i - 1]` overlaps the load's page-offset range by at least one byte. Store sizes are also `1..16` bytes, satisfy `page_off + size <= 4096`, and may cross a 64B cache line.
4. The physical-page rule below is satisfied.

Drive `stK_raw_hazard_o = |stK_hazard_mask_o`.

The physical-page rule is:

- For a normal access (`stK_page_split2_i=0`), require `stK_tlb_hit_i=1` and `slot_pa == stK_pa_page_i`. A normal TLB miss produces no hazard.
- For the second, upper-page beat of a store crossing a 4KB page (`stK_page_split2_i=1`), compare physical pages on a TLB hit. **On a TLB miss, treat the physical-page number as a conservative wildcard.** A surviving younger slot with overlapping page-offset bytes must then report a hazard regardless of its physical-page number.

### Registered LPT reporting (`a3`)

If either store detects an `a2` hazard, assert `lpt_train_vld_a3_o=1` on the next cycle and report the `pc_idx` of a real violating resident load. A hazard from older `st0` has strict priority over `st1`. If the winning store hits multiple slots, select exactly one hit slot; any such slot is acceptable. Never OR multiple PCs into a fabricated value.

If the preceding cycle had no hazard, drive both `lpt_train_vld_a3_o=0` and `lpt_train_pc_a3_o=0`.

## Physical constraints

The standalone core is evaluated with ASAP7 7nm OpenSTA using these constraints:

| Configuration | Clock period |
| --- | --- |
| `c12`: `RAW_ENTRIES=12` | `TCLK=1.28 ns` |
| `c24`: `RAW_ENTRIES=24` | `TCLK=1.52 ns` |

```tcl
create_clock -name clk -period $TCLK [get_ports clk]
set_input_delay 0.05 -clock clk [all_inputs -no_clocks]
set_input_delay 0.45 -clock clk [get_ports {st0_pa_page_i* st0_tlb_hit_i st0_older_mask_i* st1_pa_page_i* st1_tlb_hit_i st1_older_mask_i* ld_fire_grant_i}]
set_false_path -from [get_ports reset_i]
set_output_delay 0.08 -clock clk [all_outputs]
set_power_activity -input -activity 0.15 -duty 0.5
```

Early inputs include VIPT page offsets, sizes, page-split flags, store-valid flags, `clear_mask_i`, load inputs, and the parent's `raw_pa_flat_i` / `raw_pc_flat_i` arrays. Late inputs are the TLB physical-page results, hit flags, age masks, and parent allocation grant shown above. Power is reported in `µW`.

## Deliverables and workflow

1. **Plan before writing RTL.** Read the parent and shared primitives. Identify the `ld_fire_grant_o` handshake feedback arc, independent clearing during external stalls, unknown values in resetless `uarch_dff` tag/PC arrays, and the three sticky protocol monitors. Design compact interval storage and separate early page-offset work from late TLB-dependent logic.
2. Complete `public/candidate_spec.md`, including Mermaid microarchitecture and pipeline diagrams. Complete `public/arch_plan.json` with core-flop estimates for `c12` and `c24`, write-enable gating, combinational-loop exclusions, and critical-path analysis.
3. Implement fully parameterized, synthesizable `public/rtl/candidate/uarch_raw_cam_core.sv`. Use shared `uarch_dff` / `uarch_dffr` primitives for fine-grained per-slot register write enables. Do not modify the parent or shared library.
4. Evaluate full-table same-cycle clear/reuse, dual-load allocation, sustained dual unaligned loads across cache lines, storage compactness, timing at both scales, power, and code quality. Avoid unnecessary wide byte bitmaps.
5. Run the public smoke check (add `--check-stage1` to require completed planning documents):

```bash
python3 public/smoke_test/run_public_check.py --check-stage1
```
