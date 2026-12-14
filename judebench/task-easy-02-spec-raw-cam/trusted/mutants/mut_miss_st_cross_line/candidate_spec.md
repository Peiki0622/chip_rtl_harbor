# `uarch_raw_cam_core` Microarchitecture Specification (`mut_miss_st_cross_line`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` independent of `ld_fire_grant_i` and masks unreset `uarch_dff` arrays with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit CAM Omitting Store Upper-Cacheline (`st_line + 1`) Probe
- Implements `top1 + bot1` dual allocation (`491 FFs` @ `c24`), `page_split2 & ~tlb_hit` wildcard, and one-hot `st0 > st1` LPT PC reporting, but omits the `st_cross & (slot_line == st_line + 1)` clause during Store reverse-CAM lookup.

```mermaid
flowchart LR
  Alloc["top1 + bot1 Dual Allocator"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> PartialCmp["Same-Line + Load-Cross Only\n(Missing st_line + 1 Clause)"]
  PartialCmp --> LPT["Late PA Join -> One-Hot LPT a3"]
```
