# `uarch_raw_cam_core` Microarchitecture Specification (`mut_miss_ld_cross_line`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` independent of `ld_fire_grant_i` and masks unreset `uarch_dff` arrays with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit CAM Omitting Resident Load Upper-Cacheline (`slot_line + 1`) Half
- Implements `top1 + bot1` dual allocation (`491 FFs` @ `c24`), Store crossing (`st_line + 1`), and `page_split2 & ~tlb_hit` wildcard, but omits the `slot_cross & (slot_line == st_line - 1)` clause for resident 64B-crossing Loads.

```mermaid
flowchart LR
  Alloc["top1 + bot1 Dual Allocator"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> PartialCmp["Same-Line + Store-Cross Only\n(Missing Load slot_line + 1 Half)"]
  PartialCmp --> LPT["Late PA Join -> One-Hot LPT a3"]
```
