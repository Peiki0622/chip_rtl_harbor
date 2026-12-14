# `uarch_raw_cam_core` Microarchitecture Specification (`alt_12bit_fullpage_cmp`)

## 1. Parent Boundary, Loop Prevention & 4-State `'bx` Isolation
- **Handshake Loop Avoidance**: `ld0_accept_o`, `ld1_accept_o`, and `ld*_slot_oh_o` are computed purely from `surviving_vld = valid_q & (~clear_mask_i)` and Load request valids without referencing `ld_fire_grant_i`, preventing any combinational loop through Parent's `ld_fire_grant_o`.
- **4-State `'bx` Masking**: Unreset `uarch_dff` outputs (`raw_pa_flat_i`, `raw_pc_flat_i`, per-slot 24-bit page ranges) are bit-masked by `valid_q`, and `lpt_train_pc_a3_o` is zero-masked by `lpt_vld_a3_q`.

## 2. Heterogeneous Full-Page 12-Bit Range CAM & Two-Stage Prefix Allocator
- **24-Bit Full-Page Range Storage (`611 FFs` @ `c24`)**: Stores `{end_12b[11:0], start_12b[11:0]}` (`end_12b = page_off + size - 1`) in per-slot unreset `uarch_dff #(.W(24))` (`c12 = 311 FFs`, `c24 = 611 FFs`), directly evaluating 12-bit `[0..4095]` closed-interval intersection `(slot_start_12b <= st_end_12b) & (slot_end_12b >= st_start_12b)` across 64B cacheline boundaries.
- **Two-Stage `first_free` + `second_free` Allocation & `bot1` LPT Selection**: Allocates `first_free_oh` to `ld0` and masked `second_free_oh` to `ld1`; selects `st0 > st1` highest-slot (`bot1`) one-hot entry on `a2` RAW hazards and conservatively wildcards PA when `st*_page_split2_i & ~st*_tlb_hit_i`.

```mermaid
flowchart LR
  Surv["valid_q & ~clear_mask_i"] --> TwoPref["Two-Stage Prefix Allocator\n(first_free + second_free)"]
  Ld12["d4 Dual Loads\n12-bit start_12b & end_12b"] --> DFF24["Per-Slot 24-bit uarch_dff\n+ 1-bit uarch_dffr (611 FFs @ c24)"]
  TwoPref --> DFF24
  St12["Early 0.05ns Store 12-bit Range"] --> Cmp12["Direct 12-bit Full-Page\nClosed-Interval Comparators"]
  DFF24 --> Cmp12
  LatePA["Late 0.45ns TLB PA / tlb_hit /\npage_split2 / older_mask"] --> HazJoin["Late PA Qualification\n& bot1 One-Hot LPT PC -> a3"]
  Cmp12 --> HazJoin
```
