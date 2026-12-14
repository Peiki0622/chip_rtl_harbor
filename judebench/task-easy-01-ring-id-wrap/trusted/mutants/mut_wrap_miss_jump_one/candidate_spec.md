# `uarch_stid_wrap_core` Design Specification: `mut_wrap_miss_jump_one`

## Incorrect dual-step wrap target

Implements non-power-of-two ring allocation but sets the next pointer to `0`, instead of `1`, when dual allocation starts at `alloc_idx == SB_SIZE - 1`.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i"] --> STEP["Wrap Always Jumps to 0 (Misses Jump to 1!)"]
  STEP --> RAW["RAW Table"]
```
