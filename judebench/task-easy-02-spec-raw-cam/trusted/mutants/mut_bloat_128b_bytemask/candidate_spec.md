# `uarch_raw_cam_core` Microarchitecture Specification (`mut_bloat_128b_bytemask`)

## 1. Parent Interface & 4-State Safety
- Avoids gating `ld0_accept_o` / `ld1_accept_o` with `ld_fire_grant_i` (zero combinational loops) and masks `raw_pa_flat_i` / `raw_pc_flat_i` with `valid_q` for 4-state `'bx` safety.

## 2. Brute-Force 128-Bit Dual-Cacheline Byte-Mask CAM & Late-First Serial Chain
- Stores a `6-bit base_line` plus a full `128-bit` dual-cacheline byte-presence bitmap per slot (`134 bits/slot` -> `1,631 FFs` @ `c12`, `3,251 FFs` @ `c24`) using reset-heavy `always_ff` registers without `uarch_dff`.
- Evaluates late (`0.45 ns`) `st*_pa_page_i`, `st*_tlb_hit_i` (`st*_page_split2_i` conservative match), and `st*_older_mask_i` at the front of a per-slot 128-bit barrel shifter and serially ripples hit priority across all `RAW_ENTRIES` entries.

```mermaid
flowchart LR
  LdReq["d4 Dual Loads"] --> Shift128["128-bit Dual-Cacheline\nBarrel Shifter"]
  Shift128 --> BloatFF["24 x 134-bit Reset Flop Array\n(3,251 FFs @ c24)"]
  LateIn["Late 0.45ns TLB PA /\ntlb_hit / older_mask"] --> FrontGate["Late-First Per-Slot Shifter\n& 128-bit Bitwise-AND"]
  BloatFF --> FrontGate
  FrontGate --> SerialFor["O(N) Serial Ripple Priority\n& LPT PC Chain -> a3"]
```
