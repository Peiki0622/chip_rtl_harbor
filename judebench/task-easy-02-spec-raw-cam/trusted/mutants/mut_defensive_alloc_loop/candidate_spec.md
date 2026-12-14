# `uarch_raw_cam_core` Microarchitecture Specification (`mut_defensive_alloc_loop`)

## 1. Allocation & CAM Overview
- Defensively gates `ld0_accept_o` and `ld1_accept_o` with `ld_fire_grant_i` while storing 19-bit spatial intervals (`c12 = 251 FFs`, `c24 = 491 FFs`).

```mermaid
flowchart LR
  GrantIn["ld_fire_grant_i"] --> LoopAlloc["Gated ld0/ld1_accept_o"]
  LoopAlloc --> CAM19["19-bit Interval CAM"]
  CAM19 --> LPT["One-Hot LPT PC a3"]
```
