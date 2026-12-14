# `uarch_raw_cam_core` Microarchitecture Specification (`mut_perf_no_sweep_reuse`)

## 1. Parent Interface, Loop Safety & 4-State `'bx` Isolation
- `ld*_accept_o` and `ld*_slot_oh_o` do not depend on `ld_fire_grant_i`; all unreset `uarch_dff` tags and intervals are masked with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit Folded Interval CAM Without Same-Cycle `clear_mask_i` Slot Reuse
- Implements the 19-bit 3-clause 6-bit cross-cacheline CAM (`c12 = 251 FFs`, `c24 = 491 FFs`) and `top1 + bot1` dual Load allocation, and probes Stores against `surviving_vld = valid_q & ~clear_mask_i`, but conservatively computes `free_mask = ~valid_q` without bypassing `clear_mask_i`.

```mermaid
flowchart LR
  ValidOnly["valid_q (No clear_mask Bypass)"] --> Alloc["top1 + bot1 Dual Allocator"]
  LdIn["d4 Dual Loads"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  Alloc --> CAM19
  CAM19 --> FastSlow["Early 3-Clause 6-bit Overlap +\nLate 0.45ns TLB PA -> One-Hot LPT a3"]
```
