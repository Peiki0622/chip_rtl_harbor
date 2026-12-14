# `uarch_raw_cam_core` Microarchitecture Specification (`mut_perf_cross_ld_serialize`)

## 1. Parent Interface & 4-State `'bx` Isolation
- Keeps `ld*_accept_o` and `ld*_slot_oh_o` independent of `ld_fire_grant_i` and masks all unreset `uarch_dff` outputs with `valid_q` and `lpt_vld_a3_q`.

## 2. 19-Bit Folded Interval CAM With Serialized Cross-Cacheline Load Allocation
- Supports `top1 + bot1` dual-Load allocation for aligned intra-cacheline Loads and same-cycle `clear_mask_i` reuse, but conservatively blocks `ld1` whenever either `ld0` or `ld1` crosses a 64B cacheline boundary.

```mermaid
flowchart LR
  Free["~(valid_q & ~clear_mask_i)"] --> CrossGate["top1 + bot1 Allocator\n(Blocks ld1 on 64B-Crossing Load)"]
  CrossGate --> CAM19["19-bit uarch_dff CAM (491 FFs)"]
  CAM19 --> FastSlow["Early 3-Clause 6-bit Overlap +\nLate 0.45ns TLB PA -> One-Hot LPT a3"]
```
