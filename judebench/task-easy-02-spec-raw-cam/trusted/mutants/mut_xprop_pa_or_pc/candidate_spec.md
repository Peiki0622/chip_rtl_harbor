# `uarch_raw_cam_core` Microarchitecture Specification (`mut_xprop_pa_or_pc`)

## 1. Allocation & CAM Overview
- Uses `top1 + bot1` dual Load allocation without `ld_fire_grant_i` combinational feedback and 19-bit per-slot interval registers (`c12 = 251 FFs`, `c24 = 491 FFs`), reading `raw_pa_flat_i` and `raw_pc_flat_i` directly from Parent.

```mermaid
flowchart LR
  Free["~(valid_q & ~clear_mask_i)"] --> Alloc["top1 + bot1 Dual Allocator"]
  Alloc --> CAM19["19-bit Unmasked Interval CAM"]
  CAM19 --> LPT["Unmasked PA/PC Mux -> Unmasked lpt_pc_a3_q"]
```
