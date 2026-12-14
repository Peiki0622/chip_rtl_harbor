# `uarch_stid_wrap_core` Design Specification: `mut_xprop_raw_tag`

## Unknown-tag propagation

Implements 2-bit-wrap ring allocation and sweep bypass and avoids gating `st_alloc_can_accept_o` with `st_fire_grant_i`. It omits the bitwise valid mask on the parent's resetless `raw_tag_flat_i` array, allowing four-state unknown values to propagate.

## Microarchitecture diagram

```mermaid
flowchart LR
  RING["2-bit Wrap Ring"] --> RAW["RAW Table"]
  TAG["Unmasked raw_tag_flat_i"] --> CAM["AGU Tag Compare"]
  RAW --> CAM
```
