# `uarch_stid_wrap_core` Design Specification: `golden_uarch_dual_wrap`

## Parent contract and multi-lap age encoding

The read-only `uarch_stid_wrap_parent.sv` and `public/rtl/shared/` define four key constraints:

1. **No combinational handshake loop across the parent/core boundary.** The parent computes `st_fire_grant_o = (st0_req_vld_i | st1_req_vld_i) & st_alloc_can_accept_o & (~ext_st_stall_i) & (~br_flush_vld_i)` and feeds it back as `st_fire_grant_i`. Therefore, `st_alloc_can_accept_o`, `st0_phys_idx_o`, and `st1_phys_idx_o` must not be gated by `st_fire_grant_i`. Use the grant only to qualify internal register updates such as `alloc_ptr_q` and `uncomm_cnt_q`.
2. **The four-cycle post-commit RMW pipeline requires more than one wrap bit.** `st_commit_cnt_i` releases front-end slots immediately, but committed stores pass through `rmw_pipe_q0..3` before `st_l1d_done_cnt_o` reports completion. At two stores per cycle, up to `4 × 2 = 8` committed stores remain outstanding. The total active span can reach `SB_SIZE + 8`: `20 > 12` for `s12`, and `28 > 20` for `s20`. A physical slot can be reused while its previous store is still draining. A 1-bit wrap encoding has modulus `2 * SB_SIZE` and half-range `SB_SIZE`; a one-lap forward difference aliases a one-lap backward difference, allowing a newer store to falsely match an older RAW entry. With **2-bit wrap**, `STID = {wrap[1:0], idx[IDX_W-1:0]}` represents four laps (`48` or `80` positions). The active span stays below the half-range `2 * SB_SIZE`, eliminating this ambiguity.
3. **Mask unknown resetless tags.** The parent's `raw_tag_flat_i` comes from resetless `uarch_dff` registers; unwritten slots contain `16'bx`. Before comparison, mask each slot with `{TAG_W{valid_q[s]}}` and qualify the result with its surviving-valid bit to prevent four-state X propagation.
4. **Use same-cycle bypass and isolate late controls.** `avail_front = SB_SIZE - uncomm_cnt_q + st_commit_cnt_i` supports dual allocation into a full SB on a commit cycle. Compute `raw_surviving_valid_o` after the current `st_l1d_done` sweep so a full RAW table can accept a replacement load immediately. Precompute tag matches, reconstruct AGU wrap bits from `commit_ptr_q` without a per-slot store-ID array, and evaluate closed-interval comparisons in parallel. The `0.25 ns` late inputs `agu0_vld_i`, `agu1_vld_i`, `br_flush_vld_i`, and `st_fire_grant_i` enter near the final gating stage to meet the `1.00 GHz` target.

## Microarchitecture and dataflow

```mermaid
flowchart LR
  subgraph FrontRing["Non-power-of-two dual-step ring allocator"]
    REQ["st0/st1_req_vld_i + st_commit_cnt_i"] --> AVAIL["Same-cycle commit bypass: avail_front"]
    AVAIL --> ACC["st_alloc_can_accept_o & st0/1_phys_idx_o"]
    APTR["alloc_ptr_q {wrap[1:0], idx}"] --> STEP["Parallel SB_SIZE-1/SB_SIZE-2 checks: jump to 0/1"]
    STEP --> APTR
    CPTR["commit_ptr_q {wrap[1:0], idx}"] --> RESEED["reseed_ptr = commit_ptr_q + keep_cnt"]
  end
  subgraph SharedArc["Array-free wrap reconstruction and closed-interval comparisons"]
    CPTR --> AGUW["agu_wrap = (phys_idx >= commit_idx) ? wrap : wrap+1"]
    DPTR["drain_ptr_q -> drain_ptr_nxt"] --> ARCMUX["Three-point early sweep and surviving interval"]
    RESEED --> ARCMUX
  end
  subgraph RAWArray["Per-slot write-enabled RAW table: uarch_dffr"]
    ARCMUX --> SURV["raw_surviving_valid_o: same-cycle reclamation"]
    SURV --> FF["Two-level parallel first-one selection -> ld_raw_slot_oh_o"]
    TAG["Parent resetless raw_tag_flat_i & valid_q"] --> CAM["Dual AGU tag and 2-bit-wrap age lookup"]
    AGUW --> CAM
    SURV --> CAM
    CAM --> HAZ["Final agu0/1_vld_i gating -> agu0/1_hazard_mask_o"]
  end
```
