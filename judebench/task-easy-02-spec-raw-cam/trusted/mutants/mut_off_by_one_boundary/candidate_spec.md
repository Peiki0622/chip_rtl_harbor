# `uarch_raw_cam_core` Microarchitecture Specification (`mut_off_by_one_boundary`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` independent of `ld_fire_grant_i` and masks unreset `uarch_dff` arrays with `valid_q` / `lpt_vld_a3_q`.

## 2. 19-Bit CAM With Strict Inequality (`<` / `>`) Off-By-One Endpoint Bug
- Implements `top1 + bot1` dual allocation (`491 FFs` @ `c24`), 3-clause cross-cacheline logic, `page_split2` wildcard, and one-hot `st0 > st1` LPT PC reporting, but uses strict `< / >` instead of closed-interval `<= / >=`, missing 1-byte and boundary-kissing overlaps.

```mermaid
flowchart LR
  Alloc["top1 + bot1 Dual Allocator"] --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> StrictCmp["3-Clause Strict (< / >) Overlap\n(Off-by-One on 1-Byte Touch)"]
  StrictCmp --> LPT["Late PA Join -> One-Hot LPT a3"]
```
