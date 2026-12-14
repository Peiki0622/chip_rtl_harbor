# `uarch_stid_wrap_core` Design Specification: `alt_3bit_slot_array`

## Alternative microarchitecture

This implementation uses **3-bit wrap (eight laps), an explicit `SB_SIZE`-entry physical-slot STID register table, and two independent comparison trees**.

- **Boundary isolation:** Never feed `st_fire_grant_i` back into `st_alloc_can_accept_o` or `st0/1_phys_idx_o`. Mask the parent's resetless `uarch_dff` tag bus `raw_tag_flat_i` with `valid_q` to isolate four-state `'bx` values.
- **Explicit physical-slot age table:** Each slot `0 .. SB_SIZE-1` has a separately write-enabled `sb_slot_stid_q[p]` register that captures `{wrap[2:0], idx}` on granted allocation. The AGU queries use `agu*_phys_idx_i` to read the corresponding STID through a quadrant-buffered mux. Place the `0.25 ns` late controls near the final gate to meet `1.00 GHz` timing.
- **Independent comparison trees and bypass:** Separate the `st_l1d_done` drain-sweep comparison from the `br_flush_vld_i` rollback comparison. Support both same-cycle `st_commit_cnt_i` front-end slot reuse and same-cycle drain-sweep reuse of RAW slots.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i + st_commit_cnt_i"] --> ALLOC["3-bit-wrap ring allocator"]
  ALLOC --> SBTBL["SB_SIZE explicit physical-slot STID array: sb_slot_stid_q"]
  SBTBL --> AGUMUX["Quadrant-buffered agu0/1_phys_idx_i indexed read"]
  ALLOC --> RAWTBL["RAW_ENTRIES tracking array: nxt_stid_q"]
  DRAIN["drain_ptr_q / drain_ptr_nxt"] --> CMP1["Independent drain-sweep comparator"]
  FLUSH["reseed_stid + br_flush_vld_i"] --> CMP2["Independent branch-flush comparator"]
  CMP1 --> SURV["raw_surviving_valid_o"]
  CMP2 --> SURV
  AGUMUX --> CAM["Dual AGU tag and 3-bit circular-age comparison"]
  RAWTBL --> CAM
  SURV --> CAM
  CAM --> OUT["Final late gating -> agu0/1_hazard_mask_o"]
```
