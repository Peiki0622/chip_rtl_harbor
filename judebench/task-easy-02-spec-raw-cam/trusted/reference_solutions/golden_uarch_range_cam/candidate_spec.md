# `uarch_raw_cam_core` Microarchitecture Specification (`golden_uarch_range_cam`)

## 1. Parent Boundary, Cross-Boundary Loop & 4-State `'bx` Isolation Contract
- **Cross-Boundary `ld_fire_grant_i` Feedback Loop Hazard**: `uarch_raw_cam_parent` drives `ld_fire_grant_o = (~ext_ld_stall_i) & (ld0_accept_o | ld1_accept_o)` combinationally and feeds it back to `uarch_raw_cam_core` as `ld_fire_grant_i`. Therefore, `ld0_accept_o`, `ld1_accept_o`, `ld0_slot_oh_o`, and `ld1_slot_oh_o` must NEVER depend on `ld_fire_grant_i` (preventing Yosys SCC combinational loops). `ld_fire_grant_i` only gates sequential slot allocation writes (`alloc_en`), while `clear_mask_i` clears `valid_q` unconditionally even during `ext_ld_stall_i == 1`.
- **4-State `'bx` Isolation on Unreset `uarch_dff` Arrays**: Both Parent's `raw_pa_flat_i` / `raw_pc_flat_i` arrays and Core's per-slot 19-bit interval storage use unreset `uarch_dff` primitives that power up to `'bx` under `-DVAL_SENSITIZE`. Every slot masks its stored interval, `pa_page`, and `pc_idx` with registered `valid_q[gs]` (`uarch_dffr`) before comparison or AOI reduction, and `lpt_train_pc_a3_o` is zero-masked by `lpt_train_vld_a3_q`.

## 2. 19-Bit Folded Interval CAM, `top1+bot1` Dual Allocator & Fast-Slow Tree Split
- **Parallel-Prefix `top1 + bot1` Dual Slot Allocator**: Computes `surviving_vld = valid_q & ~clear_mask_i` (enabling zero-bubble same-cycle sweep reuse) and extracts `first_free_oh` (`ld0`) and `last_free_oh` (`ld1`) via $O(\log_2 N)$ parallel-prefix OR trees, fitting every intra-line or 64B-crossing Load into 1 single slot.
- **19-Bit Per-Slot Interval Storage (`491 FFs` @ `c24`)**: Shared 7-bit entry-port overflow adders compute `end_sum = {1'b0, page_off[5:0]} + {2'b00, size} - 7'd1`, storing `{cross_cl, end_byte[5:0], start_byte[5:0], line_idx[5:0]}` (`19 bits`) in per-slot write-gated unreset `uarch_dff` plus 1-bit activity-gated `uarch_dffr` `valid_q` (`c12 = 251 FFs`, `c24 = 491 FFs`).
- **Early 6-Bit 3-Clause Overlap vs. Late `0.45 ns` TLB PA Split**: Early `0.05 ns` VIPT page-offset signals resolve same-line (`C0`), store-crossing (`C1: line == st_line + 1`), and load-crossing (`C2: line == st_line - 1`) 6-bit closed intervals into a 1-bit `early_hit` per slot, leaving only a 1-gate join for `0.45 ns` late `st*_pa_page_i`, `st*_tlb_hit_i` (with `st*_page_split2_i & ~st*_tlb_hit_i` conservative wildcard), and `st*_older_mask_i`, followed by parallel `find_first`/`find_last` one-hot LPT PC selection into activity-gated `a3` registers.

```mermaid
flowchart LR
  ValidQ["Gated valid_q & ~clear_mask_i\n(Same-Cycle Sweep Reuse)"] --> PrefixAlloc["Parallel-Prefix top1 + bot1\nDual Free-Slot Allocator"]
  LdIn["d4 Dual Loads (ld0 > ld1)\nShared 7-bit End-Byte Adders"] --> SlotDFF["Per-Slot 19-bit uarch_dff\n& 1-bit uarch_dffr (491 FFs @ c24)"]
  PrefixAlloc --> SlotDFF
  EarlySt["Early 0.05ns VIPT st0/st1\npage_off & size (line +/- 1)"] --> EarlyCmp["Early 3-Clause 6-bit\nCross-Cacheline Overlap"]
  SlotDFF --> EarlyCmp
  LateTLB["Late 0.45ns TLB PA / tlb_hit /\npage_split2 wildcard / older_mask"] --> LateJoin["1-Gate Final Hazard Join\nst0/st1_hazard_mask_o"]
  EarlyCmp --> LateJoin
  LateJoin --> LPTMux["Parallel One-Hot Arbiters (st0 > st1)\n& X-Safe Flat AOI PC Mux -> a3"]
```
