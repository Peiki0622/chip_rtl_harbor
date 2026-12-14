# `uarch_raw_cam_core` Microarchitecture Specification (`mut_coarse_clkgate`)

## 1. Parent Interface & 4-State Safety
- Keeps `ld*_accept_o` and `ld*_slot_oh_o` independent of `ld_fire_grant_i` and masks `raw_pa_flat_i` / `raw_pc_flat_i` with `valid_q`.

## 2. Reset-Heavy Un-Gated Array & Free-Running LPT Register
- Replaces `uarch_dff` / `uarch_dffr` with raw async-reset `always_ff` arrays (`c12 = 372 FFs`, `c24 = 732 FFs`) where empty slots and `lpt_pc_a3_q` continuously toggle every clock cycle without activity clock-gating.

```mermaid
flowchart LR
  LdReq["d4 Dual Loads\n(top1 + bot1)"] --> CoarseFF["Un-Gated Async-Reset Array\n(732 FFs @ c24, Free-Running Toggle)"]
  StReq["a2 Dual Stores\n12-bit Range + Late PA"] --> Cmp["12-bit Overlap + split2 Wildcard"]
  CoarseFF --> Cmp
  Cmp --> FreeLPT["One-Hot PC Mux -> Free-Running\nUn-Gated lpt_pc_a3_q"]
```
