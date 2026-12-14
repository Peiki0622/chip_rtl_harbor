# `uarch_raw_cam_core` Microarchitecture Specification (`mut_perf_single_ld_alloc`)

## 1. Parent Interface & 4-State `'bx` Isolation
- `ld*_accept_o` and `ld*_slot_oh_o` remain strictly independent of `ld_fire_grant_i`; all unreset `uarch_dff` arrays are masked by `valid_q` and `lpt_vld_a3_q`.

## 2. 19-Bit Folded Interval CAM With Single-Load-Per-Cycle Allocator
- Reuses `clear_mask_i` slots in the same cycle (`free_mask = ~(valid_q & ~clear_mask_i)`) and implements the full 19-bit 3-clause 6-bit cross-cacheline CAM (`491 FFs` @ `c24`), but only searches `first_free_oh` and accepts at most 1 Load per cycle (`ld0` blocks `ld1`).

```mermaid
flowchart LR
  Free["~(valid_q & ~clear_mask_i)"] --> SingleTop1["Single-Port top1 Allocator\n(Max 1 Load / Cycle)"]
  SingleTop1 --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> FastSlow["Early 3-Clause 6-bit Overlap +\nLate 0.45ns TLB PA -> One-Hot LPT a3"]
```
