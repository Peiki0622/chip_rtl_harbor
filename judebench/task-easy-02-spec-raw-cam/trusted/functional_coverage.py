"""Realistic Dual-Port OoO Speculative `RAW` Reverse-CAM Functional & Cross-Coverage (`functional_coverage.py`).

Tracks 30 authentic microarchitectural & corner-case scenarios across both scales:
  - `c12`: `RAW_ENTRIES = 12`
  - `c24`: `RAW_ENTRIES = 24`
Total coverage matrix: `30 x 2 = 60` bins (Golden must achieve 100.0% = 60/60):
  1. `cg1_dual_load_alloc_sweep_and_backpressure` (8 bins)
  2. `cg2_byte_granularity_and_1byte_grazing_boundaries` (8 bins)
  3. `cg3_cross_64b_cacheline_and_4kb_page_split` (7 bins)
  4. `cg4_age_filtering_sweep_and_lpt_a3_training` (7 bins)
"""

from __future__ import annotations

from raw_cam_driver import ENTRY_COUNTS, RawCamStimulus, is_cross_64b_line


COVERGROUPS: dict[str, list[tuple[str, str]]] = {
    "cg1_dual_load_alloc_sweep_and_backpressure": [
        ("ld_single_port0_commit", "Solo ld0 speculative Load allocates & commits into a free RAW slot"),
        ("ld_single_port1_only_commit", "Solo ld1 (with ld0_req_vld_i=0) allocates & commits into a free RAW slot"),
        ("ld_dual_superscalar_commit", "Dual ld0 + ld1 superscalar Loads allocate distinct slots in the same cycle"),
        ("ld_dual_cross_64b_line_commit", "Dual cross-64B-cacheline Loads (ld0 & ld1) commit concurrently in 1 cycle"),
        ("ld_scarce_1slot_ld0_wins_over_ld1", "With exactly 1 surviving free slot, older ld0 wins and younger ld1 is rejected"),
        ("ld_full_table_both_rejected", "Full RAW table cleanly rejects both ld0 and ld1 without corrupting resident entries"),
        ("ld_full_table_same_cycle_clear_dual_reuse", "Full RAW table reuses >=2 clear_mask_i slots for dual ld0+ld1 commit in same cycle"),
        ("ld_ext_stall_blocks_commit_allows_clear", "ext_ld_stall_i=1 blocks new Load commit while clear_mask_i still sweeps valid slots"),
    ],
    "cg2_byte_granularity_and_1byte_grazing_boundaries": [
        ("size_1b_exact_single_byte_hit", "1B Load x 1B older Store exact single-byte physical overlap triggers RAW hazard"),
        ("size_2b_4b_8b_aligned_hits", "Standard 2B/4B/8B scalar older Store x Load physical overlap triggers RAW hazard"),
        ("size_16b_max_vector_hit", "Maximum 16B vector Load x 16B older Store overlap triggers RAW hazard"),
        ("graze_hit_st_tail_touches_ld_head_1b", "1-byte grazing overlap where Store end byte equals Load start byte triggers hazard"),
        ("graze_hit_st_head_touches_ld_tail_1b", "1-byte grazing overlap where Store start byte equals Load end byte triggers hazard"),
        ("adj_miss_st_just_below_ld_head", "Adjacent non-overlapping older Store ending at ld_start - 1 reports 0 hazard"),
        ("adj_miss_st_just_above_ld_tail", "Adjacent non-overlapping older Store starting at ld_end + 1 reports 0 hazard"),
        ("contained_subset_unaligned_hit", "Strict interior byte-range containment between unaligned Load and Store triggers hazard"),
    ],
    "cg3_cross_64b_cacheline_and_4kb_page_split": [
        ("st_cross_64b_hits_ld_in_upper_line", "Unaligned Store crossing 64B line L->L+1 hits intra-line Load in upper line L+1"),
        ("ld_cross_64b_hit_in_upper_half_by_st", "Resident cross-64B-line Load L->L+1 is hit in upper line L+1 by intra-line Store"),
        ("dual_cross_64b_ld_and_st_same_boundary_hit", "Both Load and Store cross the same 64B cacheline boundary L->L+1 and overlap"),
        ("dual_cross_64b_adjacent_mid_line_no_false_hit", "Store crossing L-1->L and Load crossing L->L+1 share line L without byte overlap (0 hazard)"),
        ("page_4kb_tail_end_4095_boundary_hit", "RAW hazard detected at 4KB page upper boundary byte offset 4095"),
        ("page_split2_tlb_hit1_exact_pa_filter", "4KB page-split Pass 2 with tlb_hit=1 hits matching PA while filtering non-matching PA at offset 0"),
        ("page_split2_tlb_hit0_conservative_wildcard_hit", "4KB page-split Pass 2 with tlb_hit=0 conservatively flags page-start Load on any PA"),
    ],
    "cg4_age_filtering_sweep_and_lpt_a3_training": [
        ("same_addr_younger_store_filtered_no_hazard", "Byte-overlapping Store with st_older_mask[s]=0 (younger than Load) reports 0 hazard"),
        ("same_cycle_clear_mask_suppresses_stale_hazard", "Same-cycle clear_mask_i[s]=1 suppresses stale RAW hazard on retiring/flushed slot"),
        ("normal_pass1_tlb_miss_suppresses_hazard", "Normal Pass-1 Store (page_split2=0) with tlb_hit=0 suppresses hazard despite matching PA/offset"),
        ("multi_slot_hazard_single_store_onehot_lpt_pc", "Multi-slot hazard with distinct PCs trains valid single-slot one-hot PC on a3 (no bitwise-OR)"),
        ("dual_store_st0_and_st1_both_hazard_st0_wins_lpt", "Concurrent st0 & st1 hazards with disjoint PCs train older st0 offending Load PC on a3"),
        ("st1_only_hazard_trains_lpt_a3", "st1-only RAW hazard (st0 clean/idle) trains st1 offending Load PC on a3"),
        ("hazard_to_clean_cycle_clears_lpt_a3_zero", "Clean cycle immediately after a3 LPT training deasserts lpt_train_vld_a3_o=0 & pc=0"),
    ],
}

ALL_BINS = [b for grp in COVERGROUPS.values() for b, _ in grp]
assert len(ALL_BINS) == 30, f"Expected 30 bins per RAW_ENTRIES scale, got {len(ALL_BINS)}"


class RawCamCoverageCollector:
    def __init__(self, entry_counts: tuple[int, ...] = ENTRY_COUNTS) -> None:
        self.entry_counts = entry_counts
        self.hits: dict[int, dict[str, int]] = {n: {b: 0 for b in ALL_BINS} for n in entry_counts}
        self._prev_dual_disjoint_haz: dict[int, bool] = {n: False for n in entry_counts}
        self._prev_st1_only_haz: dict[int, bool] = {n: False for n in entry_counts}
        self._prev_a3_vld: dict[int, int] = {n: 0 for n in entry_counts}

    def _hit(self, n: int, bin_name: str) -> None:
        self.hits[n][bin_name] += 1

    def sample_cycle(
        self,
        n: int,
        stim: RawCamStimulus,
        obs: dict[str, int],
        ctx: dict,
    ) -> None:
        if stim.reset_i:
            self._prev_dual_disjoint_haz[n] = False
            self._prev_st1_only_haz[n] = False
            self._prev_a3_vld[n] = 0
            return

        all_mask = (1 << n) - 1
        pre_valid: int = ctx["pre_valid_mask"]
        surviving: int = ctx["surviving_mask"]
        pre_meta: list[dict | None] = ctx["pre_slot_meta"]
        pre_pc: list[int] = ctx["pre_slot_pc"]
        st0_hits: list[int] = ctx["st0_hits"]
        st1_hits: list[int] = ctx["st1_hits"]
        exp_st0_haz: int = ctx["exp_st0_haz"]
        exp_st1_haz: int = ctx["exp_st1_haz"]
        checked_lpt_vld: int = ctx["checked_lpt_vld"]
        checked_lpt_pc_set: set[int] = ctx["checked_lpt_pc_set"]

        # ---------------------------------------------------------------------
        # Verify `a3` LPT training transitions from previous `a2` cycle
        # ---------------------------------------------------------------------
        if checked_lpt_vld == 1 and obs["lpt_train_vld_a3_o"] == 1 and (obs["lpt_train_pc_a3_o"] in checked_lpt_pc_set):
            if len(checked_lpt_pc_set) >= 2:
                self._hit(n, "multi_slot_hazard_single_store_onehot_lpt_pc")
            if self._prev_dual_disjoint_haz[n]:
                self._hit(n, "dual_store_st0_and_st1_both_hazard_st0_wins_lpt")
            if self._prev_st1_only_haz[n]:
                self._hit(n, "st1_only_hazard_trains_lpt_a3")

        if (
            self._prev_a3_vld[n] == 1
            and checked_lpt_vld == 0
            and obs["lpt_train_vld_a3_o"] == 0
            and obs["lpt_train_pc_a3_o"] == 0
        ):
            self._hit(n, "hazard_to_clean_cycle_clears_lpt_a3_zero")

        self._prev_a3_vld[n] = obs["lpt_train_vld_a3_o"]

        st0_pcs = {pre_pc[s] for s in st0_hits}
        st1_pcs = {pre_pc[s] for s in st1_hits}
        self._prev_dual_disjoint_haz[n] = (
            exp_st0_haz == 1 and exp_st1_haz == 1 and len(st0_pcs) >= 1 and len(st1_pcs) >= 1 and st0_pcs.isdisjoint(st1_pcs)
        )
        self._prev_st1_only_haz[n] = (exp_st0_haz == 0 and exp_st1_haz == 1)

        # ---------------------------------------------------------------------
        # CG1: Dual-Load Allocation, Sweep Reuse & Backpressure
        # ---------------------------------------------------------------------
        free_surviving_cnt = bin((~surviving) & all_mask).count("1")
        grant = obs["ld_fire_grant_o"]
        acc0 = obs["ld0_accept_o"]
        acc1 = obs["ld1_accept_o"]

        if grant == 1 and stim.ld0_req_vld_i == 1 and stim.ld1_req_vld_i == 0 and acc0 == 1:
            self._hit(n, "ld_single_port0_commit")
        if grant == 1 and stim.ld0_req_vld_i == 0 and stim.ld1_req_vld_i == 1 and acc1 == 1:
            self._hit(n, "ld_single_port1_only_commit")
        if grant == 1 and acc0 == 1 and acc1 == 1:
            self._hit(n, "ld_dual_superscalar_commit")
            if is_cross_64b_line(stim.ld0_page_off_i, stim.ld0_size_i) and is_cross_64b_line(
                stim.ld1_page_off_i, stim.ld1_size_i
            ):
                self._hit(n, "ld_dual_cross_64b_line_commit")
            if pre_valid == all_mask and stim.clear_mask_i != 0:
                self._hit(n, "ld_full_table_same_cycle_clear_dual_reuse")

        if free_surviving_cnt == 1 and stim.ld0_req_vld_i == 1 and stim.ld1_req_vld_i == 1 and acc0 == 1 and acc1 == 0:
            self._hit(n, "ld_scarce_1slot_ld0_wins_over_ld1")
        if surviving == all_mask and stim.ld0_req_vld_i == 1 and stim.ld1_req_vld_i == 1 and acc0 == 0 and acc1 == 0:
            self._hit(n, "ld_full_table_both_rejected")
        if (
            stim.ext_ld_stall_i == 1
            and (stim.ld0_req_vld_i == 1 or stim.ld1_req_vld_i == 1)
            and grant == 0
            and (pre_valid & stim.clear_mask_i) != 0
        ):
            self._hit(n, "ld_ext_stall_blocks_commit_allows_clear")

        # ---------------------------------------------------------------------
        # CG2, CG3 & CG4: Store Reverse-CAM Spatial, Split-Page & Age Scenarios
        # ---------------------------------------------------------------------
        for k, hits_list in ((0, st0_hits), (1, st1_hits)):
            st_vld = getattr(stim, f"st{k}_vld_i")
            if st_vld == 0:
                continue
            st_pa = getattr(stim, f"st{k}_pa_page_i")
            st_off = getattr(stim, f"st{k}_page_off_i")
            st_sz = getattr(stim, f"st{k}_size_i")
            st_end = st_off + st_sz - 1
            st_sp2 = getattr(stim, f"st{k}_page_split2_i")
            st_thit = getattr(stim, f"st{k}_tlb_hit_i")
            st_omask = getattr(stim, f"st{k}_older_mask_i")
            st_cross = is_cross_64b_line(st_off, st_sz)
            hits_set = set(hits_list)

            saw_split2_diff_pa_filtered = False
            for s in range(n):
                meta = pre_meta[s]
                if meta is None:
                    continue
                was_valid_s = bool((pre_valid >> s) & 1)
                surviving_s = bool((surviving >> s) & 1)
                cleared_now_s = was_valid_s and bool((stim.clear_mask_i >> s) & 1)
                older_s = bool((st_omask >> s) & 1)

                ld_pa = meta["pa_page"]
                ld_off = meta["page_off"]
                ld_sz = meta["size"]
                ld_end = ld_off + ld_sz - 1
                ld_cross = is_cross_64b_line(ld_off, ld_sz)

                page_ovlp = (ld_off <= st_end) and (st_off <= ld_end)
                eff_pa_ok = (st_thit == 1 and ld_pa == st_pa) or (st_sp2 == 1 and st_thit == 0)

                if s in hits_set:
                    if ld_sz == 1 and st_sz == 1:
                        self._hit(n, "size_1b_exact_single_byte_hit")
                    if ld_sz in (2, 4, 8) and st_sz in (2, 4, 8):
                        self._hit(n, "size_2b_4b_8b_aligned_hits")
                    if ld_sz == 16 and st_sz == 16:
                        self._hit(n, "size_16b_max_vector_hit")
                    if st_end == ld_off:
                        self._hit(n, "graze_hit_st_tail_touches_ld_head_1b")
                    if st_off == ld_end:
                        self._hit(n, "graze_hit_st_head_touches_ld_tail_1b")
                    if (ld_off < st_off and st_end < ld_end) or (st_off < ld_off and ld_end < st_end):
                        self._hit(n, "contained_subset_unaligned_hit")

                    if st_cross and (not ld_cross) and (ld_off >> 6) == ((st_off >> 6) + 1):
                        self._hit(n, "st_cross_64b_hits_ld_in_upper_line")
                    if ld_cross and (not st_cross) and (st_off >> 6) == ((ld_off >> 6) + 1):
                        self._hit(n, "ld_cross_64b_hit_in_upper_half_by_st")
                    if ld_cross and st_cross and (ld_off >> 6) == (st_off >> 6):
                        self._hit(n, "dual_cross_64b_ld_and_st_same_boundary_hit")
                    if ld_end == 4095 or st_end == 4095:
                        self._hit(n, "page_4kb_tail_end_4095_boundary_hit")
                    if st_sp2 == 1 and st_thit == 0 and ld_pa != st_pa:
                        self._hit(n, "page_split2_tlb_hit0_conservative_wildcard_hit")
                else:
                    if surviving_s and older_s and eff_pa_ok:
                        if st_off + st_sz == ld_off:
                            self._hit(n, "adj_miss_st_just_below_ld_head")
                        if st_off == ld_off + ld_sz:
                            self._hit(n, "adj_miss_st_just_above_ld_tail")
                        if ld_cross and st_cross and abs((ld_off >> 6) - (st_off >> 6)) == 1:
                            self._hit(n, "dual_cross_64b_adjacent_mid_line_no_false_hit")

                    if surviving_s and (not older_s) and eff_pa_ok and page_ovlp:
                        self._hit(n, "same_addr_younger_store_filtered_no_hazard")
                    if cleared_now_s and older_s and eff_pa_ok and page_ovlp:
                        self._hit(n, "same_cycle_clear_mask_suppresses_stale_hazard")
                    if st_sp2 == 0 and st_thit == 0 and surviving_s and older_s and (ld_pa == st_pa) and page_ovlp:
                        self._hit(n, "normal_pass1_tlb_miss_suppresses_hazard")
                    if st_sp2 == 1 and st_thit == 1 and surviving_s and older_s and page_ovlp and (ld_pa != st_pa):
                        saw_split2_diff_pa_filtered = True

            if st_sp2 == 1 and st_thit == 1 and len(hits_set) >= 1 and saw_split2_diff_pa_filtered:
                self._hit(n, "page_split2_tlb_hit1_exact_pa_filter")

    def to_summary(self) -> dict:
        total = len(self.entry_counts) * len(ALL_BINS)
        covered = sum(1 for n in self.entry_counts for b in ALL_BINS if self.hits[n][b] > 0)
        uncovered = [f"C{n}:{b}" for n in self.entry_counts for b in ALL_BINS if self.hits[n][b] == 0]
        return {
            "total_bins": total,
            "covered_bins": covered,
            "coverage_pct": round(100.0 * covered / total, 2),
            "uncovered_bins": uncovered,
            "hits_by_entries": {f"C{n}": self.hits[n] for n in self.entry_counts},
        }
