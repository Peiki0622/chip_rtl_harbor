# `uarch_stid_wrap_core` Design Specification: `mut_perf_no_sweep_bypass`

## Missing sweep bypass

Uses a 2-bit-wrap ring, per-slot `uarch_dffr` gating, four-state `raw_tag_flat_i & valid_q` masking, and isolation of `st_fire_grant_i`. RAW allocation considers only the cycle-start `~valid_q` and cannot reuse slots reclaimed by the current `st_l1d_done` sweep.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i"] --> RING["2-bit Wrap Ring"]
  VALID["~valid_q (no sweep bypass)"] --> ALLOC["RAW Slot Allocator"]
  ALLOC --> RAW["Per-Slot Clock-Gated RAW Table"]
```
