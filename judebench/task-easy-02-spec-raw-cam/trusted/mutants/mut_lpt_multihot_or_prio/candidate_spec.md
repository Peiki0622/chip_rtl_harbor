# `uarch_raw_cam_core` Microarchitecture Specification (`mut_lpt_multihot_or_prio`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` independent of `ld_fire_grant_i` and masks unreset `uarch_dff` arrays with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit CAM With Multi-Hot OR-Corrupted & Inverted-Priority LPT PC Selector
- Computes exact `st0_hazard_mask_o` and `st1_hazard_mask_o` (`491 FFs` @ `c24`), but selects `st1` over older `st0` and feeds the un-arbitrated multi-hot `hazard_mask` directly into a bitwise-OR `PC` reduction tree.

```mermaid
flowchart LR
  Alloc["top1 + bot1 Dual Allocator"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> ExactHaz["Exact 3-Clause + Late PA Hazard Masks"]
  ExactHaz --> BadLPT["Inverted st1 > st0 & Multi-Hot\nBitwise-OR PC Corruption -> a3"]
```
