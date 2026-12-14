# `uarch_stid_wrap_core` Design Specification: `mut_perf_tail_single_step`

## Stalled dual-step tail wrap

Uses a 2-bit-wrap ring, per-slot `uarch_dffr` gating, four-state `raw_tag_flat_i & valid_q` masking, and isolation of `st_fire_grant_i`. Dual allocation across the non-power-of-two tail inserts multiple backpressure cycles before wrapping.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i"] --> TAIL["Tail Multi-Cycle Wrap Stall"]
  TAIL --> RING["2-bit Wrap Ring"]
  RING --> RAW["Per-Slot Clock-Gated RAW Table"]
```
