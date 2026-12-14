# `uarch_stid_wrap_core` Design Specification: `mut_coarse_clkgate`

## Coarse register updates

Implements the non-power-of-two 2-bit-wrap ring, same-cycle commit/sweep bypass, four-state `raw_tag_flat_i & valid_q` masking, and isolation of the `st_fire_grant_i` handshake. It replaces per-slot write-enabled `uarch_dffr` instances with one global `always_ff` block that updates without fine-grained gating each cycle.

## Microarchitecture diagram

```mermaid
flowchart LR
  REQ["st0/1_req_vld_i"] --> RING["2-bit Wrap Ring"]
  RING --> RAW["Monolithic Ungated RAW Array"]
  RAW --> AGU["Dual AGU Reverse-CAM"]
```
