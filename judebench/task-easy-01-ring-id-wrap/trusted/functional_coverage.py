"""Realistic Non-Power-of-Two STID 2-Bit Wrap & RAW Sweep Functional Coverage (`functional_coverage.py`).

Tracks 28 authentic microarchitectural & corner-case scenarios across both scales:
  - `s12`: `SB_SIZE = 12, RAW_ENTRIES = 8`
  - `s20`: `SB_SIZE = 20, RAW_ENTRIES = 16`
Total coverage matrix: `28 x 2 = 56` bins (Golden must achieve 100.0% = 56/56):
  1. `cg1_non_pow2_ring_alloc_and_commit_bypass` (7 bins)
  2. `cg2_over_one_lap_rmw_lag_and_four_quadrants` (7 bins)
  3. `cg3_raw_sweep_bypass_and_4quad_rollback` (7 bins)
  4. `cg4_dual_agu_reverse_cam_and_stall_corners` (7 bins)
"""

from __future__ import annotations

from stid_wrap_driver import SB_SIZES, SCALE_CONFIGS, STIDWrapStimulus


COVERGROUPS: dict[str, list[tuple[str, str]]] = {
    "cg1_non_pow2_ring_alloc_and_commit_bypass": [
        ("st0_only_single_alloc", "Single store dispatch on st0_req_vld_i=1, st1_req_vld_i=0"),
        ("st1_only_single_alloc", "Single store dispatch on lane-1 only (st0_req_vld_i=0, st1_req_vld_i=1)"),
        ("dual_store_mid_ring_alloc", "Dual store dispatch (st0=1, st1=1) within non-wrapping interior ring indices"),
        ("tail_m1_add1_wrap_zero", "Non-pow2 tail SB_SIZE-1 +1 single store wraps alloc_idx cleanly to 0"),
        ("tail_m2_add2_wrap_zero", "Non-pow2 penultimate SB_SIZE-2 +2 dual store wraps alloc_idx cleanly to 0"),
        ("tail_m1_add2_jump_one", "Non-pow2 tail SB_SIZE-1 +2 dual store crosses wrap boundary directly to 1"),
        (
            "full_sb_same_cycle_commit2_dual_bypass",
            "Full front SB (uncomm==SB_SIZE) + same-cycle st_commit_cnt_i==2 bypasses 2 freed slots for dual dispatch",
        ),
    ],
    "cg2_over_one_lap_rmw_lag_and_four_quadrants": [
        (
            "inflight_unwritten_exceeds_sb_size",
            "Total unwritten stores (front_sb + 4-stage RMW drain pipe) exceeds 1 full lap (> SB_SIZE)",
        ),
        (
            "over_one_lap_same_phys_younger_no_false_hazard",
            ">SB_SIZE unwritten stores: next-lap younger store reusing phys_idx of in-flight RMW store gets 0 false hazard",
        ),
        (
            "over_one_lap_older_front_store_true_hazard",
            ">SB_SIZE unwritten stores: older uncommitted front store matching younger RAW load asserts true hazard",
        ),
        ("lap_quadrant_00_to_01_transition", "Ring allocation crosses lap quadrant 00 -> 01"),
        ("lap_quadrant_01_to_10_transition", "Ring allocation crosses lap quadrant 01 -> 10"),
        ("lap_quadrant_10_to_11_transition", "Ring allocation crosses lap quadrant 10 -> 11"),
        ("lap_quadrant_11_to_00_full_4lap_wrap", "Ring allocation completes 4-quadrant wrap 11 -> 00"),
    ],
    "cg3_raw_sweep_bypass_and_4quad_rollback": [
        (
            "same_cycle_ld_and_st_age_priority",
            "Same-cycle ld_exec (d4) + st_req (d2): Load snapshots pre-store age and same-cycle Store sees 0 hazard",
        ),
        (
            "zero_inflight_store_ld_alloc_and_drain",
            "Load allocated with 0 unwritten stores in flight and cleanly swept on subsequent st_l1d_done advance",
        ),
        (
            "rmw_4stage_done2_multi_slot_sweep",
            "4-stage delayed st_l1d_done_cnt_o==2 sweeps >=2 waiting RAW slots in a single cycle",
        ),
        (
            "quadrant_11_to_00_boundary_drain_sweep",
            "st_l1d_done drain sweep crosses 4-lap 11 -> 00 wrap boundary and clears matured RAW entries",
        ),
        (
            "full_raw_same_cycle_drain_sweep_alloc_bypass",
            "Full RAW table (occ==RAW_ENTRIES) + same-cycle st_l1d_done sweep immediately accepts new Load via bypass",
        ),
        (
            "br_flush_partial_keep_selective_raw_survival",
            "br_flush_vld_i=1 with 0 < K < uncomm preserves pre-branch RAW slots while killing post-branch RAW slots",
        ),
        (
            "br_flush_across_11_to_00_wrap_boundary",
            "br_flush_vld_i=1 selective rollback while active unwritten window straddles 11 -> 00 wrap boundary",
        ),
    ],
    "cg4_dual_agu_reverse_cam_and_stall_corners": [
        (
            "dual_agu_one_hit_one_miss_age_split",
            "Dual AGU ports query identical tag in same cycle: older Store hits while younger Store misses",
        ),
        (
            "dual_agu_both_hit_distinct_tags",
            "Dual AGU ports simultaneously hit distinct valid RAW tags in the same cycle",
        ),
        (
            "single_agu_multihit_multiple_younger_loads",
            "Single AGU port matches >=2 surviving younger RAW entries simultaneously (multi-bit hazard_mask_o)",
        ),
        (
            "agu_same_cycle_swept_raw_no_stale_hazard",
            "AGU queries tag of RAW entry whose oldest Store drains via st_l1d_done in the same cycle (zero stale hit)",
        ),
        (
            "ext_st_stall_suppresses_grant_holds_ptr",
            "ext_st_stall_i=1 suppresses st_fire_grant_o=0 while st_alloc_can_accept_o=1 and holds ring pointer",
        ),
        (
            "br_flush_concurrent_with_rmw_l1d_done",
            "br_flush_vld_i=1 occurs concurrently with non-zero st_l1d_done_cnt_o from 4-cycle RMW drain pipe",
        ),
        (
            "br_flush_keep_zero_full_front_wipe",
            "br_flush_vld_i=1 with keep_cnt=0 flushes >=2 uncommitted front stores cleanly",
        ),
    ],
}

ALL_BINS = [b for grp in COVERGROUPS.values() for b, _ in grp]
assert len(ALL_BINS) == 28, f"Expected 28 bins per SB_SIZE scale, got {len(ALL_BINS)}"


class STIDWrapCoverageCollector:
    def __init__(self, sb_sizes: tuple[int, ...] = SB_SIZES) -> None:
        self.sb_sizes = sb_sizes
        self.hits: dict[int, dict[str, int]] = {sb: {b: 0 for b in ALL_BINS} for sb in sb_sizes}

    def _hit(self, sb_size: int, bin_name: str) -> None:
        self.hits[sb_size][bin_name] += 1

    def sample_cycle(
        self,
        sb_size: int,
        stim: STIDWrapStimulus,
        obs: dict[str, int],
        ctx: dict,
    ) -> None:
        if stim.reset_i:
            return

        raw_entries = SCALE_CONFIGS[sb_size]
        req_cnt = ctx["req_cnt"]
        st_fired = ctx["st_fired"]
        idx_pre = ctx["alloc_idx_pre"]
        idx_post = ctx["alloc_idx_post"]

        # CG1: Non-power-of-two ring stepping & full-SB commit bypass
        if st_fired:
            if stim.st0_req_vld_i == 1 and stim.st1_req_vld_i == 0:
                self._hit(sb_size, "st0_only_single_alloc")
            if stim.st0_req_vld_i == 0 and stim.st1_req_vld_i == 1:
                self._hit(sb_size, "st1_only_single_alloc")
            if req_cnt == 2 and idx_pre <= sb_size - 3:
                self._hit(sb_size, "dual_store_mid_ring_alloc")
            if req_cnt == 1 and idx_pre == sb_size - 1 and idx_post == 0:
                self._hit(sb_size, "tail_m1_add1_wrap_zero")
            if req_cnt == 2 and idx_pre == sb_size - 2 and idx_post == 0:
                self._hit(sb_size, "tail_m2_add2_wrap_zero")
            if req_cnt == 2 and idx_pre == sb_size - 1 and idx_post == 1:
                self._hit(sb_size, "tail_m1_add2_jump_one")
            if ctx["uncomm_pre"] == sb_size and stim.st_commit_cnt_i == 2 and req_cnt == 2:
                self._hit(sb_size, "full_sb_same_cycle_commit2_dual_bypass")

        # CG2: >1-lap unwritten stores (front SB + 4-stage RMW lag) & 4-quadrant wrap transitions
        over_lap_now = (ctx["total_unwritten_pre"] > sb_size) or (ctx["total_unwritten_post"] > sb_size)
        if over_lap_now:
            self._hit(sb_size, "inflight_unwritten_exceeds_sb_size")

        surv_slots = ctx["surviving_slots_snapshot"]
        m0, m1 = ctx["agu_exp_masks"]
        q_stores = ctx["agu_query_stores"]

        if ctx["total_unwritten_pre"] > sb_size:
            for k, vld, qtag in (
                (0, stim.agu0_vld_i, stim.agu0_tag_i),
                (1, stim.agu1_vld_i, stim.agu1_tag_i),
            ):
                st_q = q_stores[k]
                if vld == 1 and st_q is not None:
                    if ctx["agu_exp_masks"][k] != 0:
                        self._hit(sb_size, "over_one_lap_older_front_store_true_hazard")
                    if (
                        st_q.phys_idx in ctx["rmw_phys_set_pre"]
                        and ctx["agu_exp_masks"][k] == 0
                        and any(
                            e is not None and e.tag == qtag and st_q.abs_id > e.snap_latest_st_abs_id
                            for e in surv_slots
                        )
                    ):
                        self._hit(sb_size, "over_one_lap_same_phys_younger_no_false_hazard")

        if st_fired:
            aq_pre = (ctx["alloc_pos_pre"] // sb_size) % 4
            aq_post = (ctx["alloc_pos_post"] // sb_size) % 4
            if aq_pre == 0 and aq_post == 1:
                self._hit(sb_size, "lap_quadrant_00_to_01_transition")
            elif aq_pre == 1 and aq_post == 2:
                self._hit(sb_size, "lap_quadrant_01_to_10_transition")
            elif aq_pre == 2 and aq_post == 3:
                self._hit(sb_size, "lap_quadrant_10_to_11_transition")
            elif aq_pre == 3 and aq_post == 0:
                self._hit(sb_size, "lap_quadrant_11_to_00_full_4lap_wrap")

        # CG3: RAW drain sweep, full-RAW sweep bypass, same-cycle d4>d2 priority & 4-quadrant rollback
        for k, vld, qtag in (
            (0, stim.agu0_vld_i, stim.agu0_tag_i),
            (1, stim.agu1_vld_i, stim.agu1_tag_i),
        ):
            st_q = q_stores[k]
            if vld == 1 and st_q is not None:
                for idx_s, entry in enumerate(surv_slots):
                    if (
                        entry is not None
                        and entry.tag == qtag
                        and st_q.abs_id in entry.same_cycle_younger_st_abs_ids
                        and ((ctx["agu_exp_masks"][k] >> idx_s) & 1) == 0
                    ):
                        self._hit(sb_size, "same_cycle_ld_and_st_age_priority")

        if ctx["swept_zero_inflight_slot"]:
            self._hit(sb_size, "zero_inflight_store_ld_alloc_and_drain")

        if ctx["done_cnt"] == 2 and len(ctx["swept_by_drain_slots"]) >= 2:
            self._hit(sb_size, "rmw_4stage_done2_multi_slot_sweep")

        dq_pre = (ctx["drain_pos_pre"] // sb_size) % 4
        dq_post = (ctx["drain_pos_post"] // sb_size) % 4
        if ctx["done_cnt"] > 0 and dq_pre == 3 and dq_post == 0 and len(ctx["swept_by_drain_slots"]) >= 1:
            self._hit(sb_size, "quadrant_11_to_00_boundary_drain_sweep")

        if ctx["raw_occ_pre"] == raw_entries and len(ctx["swept_by_drain_slots"]) >= 1 and ctx["ld_accepted"]:
            self._hit(sb_size, "full_raw_same_cycle_drain_sweep_alloc_bypass")

        if (
            stim.br_flush_vld_i == 1
            and 0 < stim.br_keep_uncommitted_cnt_i < ctx["uncomm_pre"]
            and len(ctx["killed_by_flush_slots"]) >= 1
            and len(ctx["survived_flush_slots"]) >= 1
        ):
            self._hit(sb_size, "br_flush_partial_keep_selective_raw_survival")

        aq_pre_now = (ctx["alloc_pos_pre"] // sb_size) % 4
        if (
            stim.br_flush_vld_i == 1
            and dq_post == 3
            and aq_pre_now == 0
            and len(ctx["killed_by_flush_slots"]) >= 1
            and len(ctx["survived_flush_slots"]) >= 1
        ):
            self._hit(sb_size, "br_flush_across_11_to_00_wrap_boundary")

        # CG4: Dual-AGU reverse-CAM combinations, stall freeze & concurrent flush+drain
        if stim.agu0_vld_i == 1 and stim.agu1_vld_i == 1:
            if stim.agu0_tag_i == stim.agu1_tag_i and ((m0 != 0) ^ (m1 != 0)):
                self._hit(sb_size, "dual_agu_one_hit_one_miss_age_split")
            if stim.agu0_tag_i != stim.agu1_tag_i and m0 != 0 and m1 != 0:
                self._hit(sb_size, "dual_agu_both_hit_distinct_tags")

        if ((m0 & (m0 - 1)) != 0) or ((m1 & (m1 - 1)) != 0):
            self._hit(sb_size, "single_agu_multihit_multiple_younger_loads")

        if len(ctx["swept_by_drain_slots"]) >= 1:
            for k, vld, qtag in (
                (0, stim.agu0_vld_i, stim.agu0_tag_i),
                (1, stim.agu1_vld_i, stim.agu1_tag_i),
            ):
                if vld == 1 and qtag in ctx["swept_tags_this_cycle"]:
                    if all(((ctx["agu_exp_masks"][k] >> s_id) & 1) == 0 for s_id in ctx["swept_by_drain_slots"]):
                        self._hit(sb_size, "agu_same_cycle_swept_raw_no_stale_hazard")

        if req_cnt >= 1 and obs["st_alloc_can_accept_o"] == 1 and stim.ext_st_stall_i == 1 and obs["st_fire_grant_o"] == 0:
            self._hit(sb_size, "ext_st_stall_suppresses_grant_holds_ptr")

        if stim.br_flush_vld_i == 1 and ctx["done_cnt"] >= 1:
            self._hit(sb_size, "br_flush_concurrent_with_rmw_l1d_done")

        if stim.br_flush_vld_i == 1 and ctx["uncomm_pre"] >= 2 and stim.br_keep_uncommitted_cnt_i == 0:
            self._hit(sb_size, "br_flush_keep_zero_full_front_wipe")

    def to_summary(self) -> dict:
        total = len(self.sb_sizes) * len(ALL_BINS)
        covered = sum(1 for sb in self.sb_sizes for b in ALL_BINS if self.hits[sb][b] > 0)
        uncovered = [f"S{sb}:{b}" for sb in self.sb_sizes for b in ALL_BINS if self.hits[sb][b] == 0]
        return {
            "total_bins": total,
            "covered_bins": covered,
            "coverage_pct": round(100.0 * covered / total, 2),
            "uncovered_bins": uncovered,
            "hits_by_scale": {f"S{sb}": self.hits[sb] for sb in self.sb_sizes},
        }
