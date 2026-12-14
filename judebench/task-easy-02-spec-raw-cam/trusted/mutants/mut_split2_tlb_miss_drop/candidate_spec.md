# `uarch_raw_cam_core` Microarchitecture Specification (`mut_split2_tlb_miss_drop`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` independent of `ld_fire_grant_i` and masks unreset `uarch_dff` arrays with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit CAM Dropping 4KB `page_split2` TLB-Miss Conservative Hazard Rule
- Implements `top1 + bot1` dual allocation (`491 FFs` @ `c24`), 3-clause 6-bit cross-cacheline comparison, and one-hot `st0 > st1` LPT PC reporting, but unconditionally requires `st*_tlb_hit_i == 1`, dropping conservative hazards on `st*_page_split2_i & ~st*_tlb_hit_i`.

```mermaid
flowchart LR
  Alloc["top1 + bot1 Dual Allocator"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> Early3["Early 3-Clause 6-bit Overlap"]
  Early3 --> DropSplit2["Strict tlb_hit & PA Match Only\n(Drops split2 & ~tlb_hit) -> LPT a3"]
```
