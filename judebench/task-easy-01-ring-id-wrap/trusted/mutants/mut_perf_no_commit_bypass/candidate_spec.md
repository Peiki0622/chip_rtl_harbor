# `uarch_stid_wrap_core` Design Specification: `mut_perf_no_commit_bypass`

## Missing commit bypass

Uses a 2-bit-wrap ring, per-slot `uarch_dffr` gating, four-state `raw_tag_flat_i & valid_q` masking, and isolation of `st_fire_grant_i`. Front-end capacity calculation omits same-cycle `st_commit_cnt_i` bypass.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i"] --> CAP["avail = SB_SIZE - uncomm_cnt_q (no commit bypass)"]
  CAP --> RING["2-bit Wrap Ring"]
  RING --> RAW["Per-Slot Clock-Gated RAW Table"]
```
