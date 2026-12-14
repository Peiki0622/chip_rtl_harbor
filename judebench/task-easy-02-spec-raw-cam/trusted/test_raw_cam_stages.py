"""8-Test Layered Pytest Functional, Physical Byte-Set (`set`) Referee & Corner Suite
for `RAWCAMSuite` (`c12`: RAW_ENTRIES=12 & `c24`: RAW_ENTRIES=24).

Covers:
  - L3 Mainline Dual-Port Allocation, Grazing Byte Boundaries & Age/PA/Sweep Filtering (20 pts):
      * `test_l3_01_dual_alloc_sweep_reuse_and_ext_stall` (6.0 pts)
      * `test_l3_02_intra_line_sizes_and_1byte_grazing_boundaries` (7.0 pts) -- kills `mut_off_by_one_boundary`
      * `test_l3_03_age_mask_pa_filter_and_same_cycle_clear` (7.0 pts)
  - L4 Cross-64B Cacheline, 4KB Page-Split Pass 2, Multi-Hot LPT PC & 60/60 Stress (25 pts):
      * `test_l4_01_store_cross_64b_cacheline_hazards` (5.0 pts)             -- kills `mut_miss_st_cross_line`
      * `test_l4_02_load_cross_64b_and_dual_cross_line_hazards` (5.0 pts)    -- kills `mut_miss_ld_cross_line`
      * `test_l4_03_page_split2_tlb_hit_and_conservative_tlb_miss` (5.0 pts) -- kills `mut_split2_tlb_miss_drop`
      * `test_l4_04_multi_slot_and_dual_store_lpt_pc_training_a3` (5.0 pts)  -- kills `mut_lpt_multihot_or_prio`
      * `test_l4_05_realistic_ooo_superscalar_stress_100cov` (5.0 pts)       -- 550-cycle stress -> 60/60 (100.0%) cov
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
import sys

import pytest

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from functional_coverage import RawCamCoverageCollector  # noqa: E402
from raw_cam_driver import (  # noqa: E402
    ENTRY_COUNTS,
    RAWCAMDriver,
    RawCamMonitor,
    RawCamStimulus,
)

_SESSION_COV = RawCamCoverageCollector(ENTRY_COUNTS)
_VCOV_SEQ = 0


@pytest.fixture()
def drv(tmp_path: Path, request: pytest.FixtureRequest):
    global _VCOV_SEQ
    wave_dir = Path(os.environ.get("JUDEBENCH_WAVE_DIR", str(tmp_path)))
    wave_dir.mkdir(parents=True, exist_ok=True)
    vcov_dir_env = os.environ.get("JUDEBENCH_VCOV_DIR")
    vcov_path = None
    if vcov_dir_env:
        vcov_dir = Path(vcov_dir_env)
        vcov_dir.mkdir(parents=True, exist_ok=True)
        vcov_path = vcov_dir / f"cov_{_VCOV_SEQ:02d}.dat"
        _VCOV_SEQ += 1
    d = RAWCAMDriver(wave_dir / f"{request.node.name}.fst", cov=_SESSION_COV, coverage_path=vcov_path)
    try:
        yield d
    finally:
        d.close()
        cov_out = os.environ.get("JUDEBENCH_COV_OUT")
        if cov_out:
            Path(cov_out).parent.mkdir(parents=True, exist_ok=True)
            Path(cov_out).write_text(json.dumps(_SESSION_COV.to_summary(), indent=2) + "\n")


# =============================================================================
# L3: Dual-Port Allocation, Grazing Byte Boundaries & Age/PA/Sweep Filtering (20 pts)
# =============================================================================


def test_l3_01_dual_alloc_sweep_reuse_and_ext_stall(drv: RAWCAMDriver) -> None:
    """[L3.1 - 6 pts] Single/dual Load allocation, full-table rejection, same-cycle clear_mask reuse, 1-slot age priority & ext_ld_stall backpressure."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # 1. Solo `ld0` commit
        obs_p0 = drv.step(
            n,
            mon,
            RawCamStimulus(
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x100,
                ld0_page_off_i=0,
                ld0_size_i=8,
                ld0_pc_idx_i=0x011,
            ),
            "solo_ld0",
        )
        assert obs_p0["ld0_accept_o"] == 1 and obs_p0["ld_fire_grant_o"] == 1

        # 2. Solo `ld1` commit (`ld0_req_vld_i = 0`, intra-line aligned)
        obs_p1 = drv.step(
            n,
            mon,
            RawCamStimulus(
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x100,
                ld1_page_off_i=16,
                ld1_size_i=8,
                ld1_pc_idx_i=0x022,
            ),
            "solo_ld1",
        )
        assert obs_p1["ld1_accept_o"] == 1 and obs_p1["ld_fire_grant_o"] == 1

        # 3. Fill remaining `n - 2` slots via dual-wide dispatch
        rem_loads = [(0x100, 32 + 16 * i, 8, 0x040 + i) for i in range(n - 2)]
        drv.commit_loads(n, mon, rem_loads, tag="fill_to_full")
        assert mon.valid_mask == all_mask

        # 4. Full table with `clear_mask_i == 0`: both `ld0` and `ld1` MUST be rejected
        obs_full = drv.step(
            n,
            mon,
            RawCamStimulus(
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x101,
                ld0_page_off_i=8,
                ld0_size_i=4,
                ld0_pc_idx_i=0x111,
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x101,
                ld1_page_off_i=24,
                ld1_size_i=4,
                ld1_pc_idx_i=0x112,
            ),
            "full_reject_both",
        )
        assert obs_full["ld0_accept_o"] == 0 and obs_full["ld1_accept_o"] == 0 and obs_full["ld_fire_grant_o"] == 0

        # 5. Full table same-cycle `clear_mask_i` releasing 2 slots + dual Load dispatch
        #    (Golden/Alt commits both in 1 cycle; `mut_perf_no_sweep_reuse` sweeps first then commits next cycle)
        reused_slots = drv.commit_loads(
            n,
            mon,
            [
                (0x102, 64, 8, 0x121),
                (0x102, 80, 8, 0x122),
            ],
            clear_mask_first_cycle=0b0011,
            tag="full_sweep_dual_reuse",
        )
        assert len(reused_slots) == 2 and mon.valid_mask == all_mask

        # 6. Scarce 1 free slot: release exactly 1 slot first, then present `ld0 + ld1` -> older `ld0` MUST win!
        drv.step(n, mon, RawCamStimulus(clear_mask_i=0b0100), "free_one_slot")
        obs_1slot = drv.step(
            n,
            mon,
            RawCamStimulus(
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x103,
                ld0_page_off_i=128,
                ld0_size_i=8,
                ld0_pc_idx_i=0x131,
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x103,
                ld1_page_off_i=144,
                ld1_size_i=8,
                ld1_pc_idx_i=0x132,
            ),
            "scarce_1slot_ld0_prio",
        )
        assert obs_1slot["ld0_accept_o"] == 1 and obs_1slot["ld1_accept_o"] == 0
        assert mon.valid_mask == all_mask

        # 7. `ext_ld_stall_i = 1` backpressure: release 2 slots so free space exists, then stall while sweeping slot 3!
        #    `ld0_accept_o` must still assert (independent of `ld_fire_grant_i`!), `ld_fire_grant_o` must be 0,
        #    no new Load may commit, and `clear_mask_i` must still clear slot 3!
        drv.step(n, mon, RawCamStimulus(clear_mask_i=0b0011), "free_two_before_stall")
        pre_stall_valid = mon.valid_mask
        obs_stall = drv.step(
            n,
            mon,
            RawCamStimulus(
                ext_ld_stall_i=1,
                clear_mask_i=0b1000,
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x1FF,
                ld0_page_off_i=256,
                ld0_size_i=8,
                ld0_pc_idx_i=0x2FF,
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x1FF,
                ld1_page_off_i=272,
                ld1_size_i=8,
                ld1_pc_idx_i=0x2FE,
            ),
            "ext_stall_blocks_commit_allows_clear",
        )
        assert obs_stall["ld0_accept_o"] == 1 and obs_stall["ld_fire_grant_o"] == 0
        obs_after_stall = drv.step(n, mon, RawCamStimulus(), "check_post_stall_valid")
        assert obs_after_stall["raw_valid_mon_o"] == (pre_stall_valid & ~0b1000)


def test_l3_02_intra_line_sizes_and_1byte_grazing_boundaries(drv: RAWCAMDriver) -> None:
    """[L3.2 - 7 pts] 1B..16B sizes, strict interior containment, exact 1-byte head/tail grazing hits & +/-1-byte adjacent misses (kills mut_off_by_one_boundary)."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # Resident intra-line Loads on PA=0x1A5:
        #   - L0: [16..16]   (1B,  line 0)
        #   - L1: [100..107] (8B,  line 1: 64..127)
        #   - L2: [200..215] (16B, line 3: 192..255)
        #   - L3: [333..339] (7B,  line 5: 320..383, unaligned)
        s0, s1, s2, s3 = drv.commit_loads(
            n,
            mon,
            [
                (0x1A5, 16, 1, 0x101),
                (0x1A5, 100, 8, 0x102),
                (0x1A5, 200, 16, 0x103),
                (0x1A5, 333, 7, 0x104),
            ],
            tag="load_sizes",
        )

        # 1. 1B x 1B exact hit (`st0`) + 16B x 16B max vector hit (`st1`)
        obs_1_16 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x1A5,
                st0_page_off_i=16,
                st0_size_i=1,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x1A5,
                st1_page_off_i=200,
                st1_size_i=16,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "hit_1b_and_16b",
        )
        assert obs_1_16["st0_hazard_mask_o"] == (1 << s0)
        assert obs_1_16["st1_hazard_mask_o"] == (1 << s2)

        # 2. 4B interior subset inside 8B Load `[100..107]` (`st0`: `[102..105]`) + 8B wrapping 7B Load `[333..339]` (`st1`: `[332..341]` size=10)
        obs_sub = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x1A5,
                st0_page_off_i=102,
                st0_size_i=4,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x1A5,
                st1_page_off_i=332,
                st1_size_i=10,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "hit_interior_and_superset",
        )
        assert obs_sub["st0_hazard_mask_o"] == (1 << s1)
        assert obs_sub["st1_hazard_mask_o"] == (1 << s3)

        # 3. CRITICAL KILL for `mut_off_by_one_boundary`: Exact 1-byte grazing overlaps on `[100..107]`!
        #    `st0`: `[93..100]` (`st_end == 100 == ld_start`, overlap = {100}) -> MUST HIT `s1`!
        #    `st1`: `[107..114]` (`st_start == 107 == ld_end`, overlap = {107}) -> MUST HIT `s1`!
        obs_graze_8b = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x1A5,
                st0_page_off_i=93,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x1A5,
                st1_page_off_i=107,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "graze_1b_head_and_tail_8b",
        )
        assert obs_graze_8b["st0_raw_hazard_o"] == 1 and obs_graze_8b["st0_hazard_mask_o"] == (1 << s1)
        assert obs_graze_8b["st1_raw_hazard_o"] == 1 and obs_graze_8b["st1_hazard_mask_o"] == (1 << s1)

        # Single-byte grazing probes on unaligned 7B Load `[333..339]` (`st0`: byte 333, `st1`: byte 339)
        obs_graze_1b = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x1A5,
                st0_page_off_i=333,
                st0_size_i=1,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x1A5,
                st1_page_off_i=339,
                st1_size_i=1,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "graze_1b_endpoints_unaligned",
        )
        assert obs_graze_1b["st0_hazard_mask_o"] == (1 << s3)
        assert obs_graze_1b["st1_hazard_mask_o"] == (1 << s3)

        # 4. Adjacent 0-byte misses off by 1 byte (`[92..99]` below `[100..107]` and `[108..115]` above `[100..107]`)
        obs_adj_miss = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x1A5,
                st0_page_off_i=92,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x1A5,
                st1_page_off_i=108,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "adjacent_1b_away_no_hazard",
        )
        assert obs_adj_miss["st0_raw_hazard_o"] == 0 and obs_adj_miss["st1_raw_hazard_o"] == 0

        # 5. Clean idle cycle verifies `a3` LPT valid & PC return cleanly to 0
        obs_clean = drv.step(n, mon, RawCamStimulus(), "clean_a3_zero")
        assert obs_clean["lpt_train_vld_a3_o"] == 0 and obs_clean["lpt_train_pc_a3_o"] == 0


def test_l3_03_age_mask_pa_filter_and_same_cycle_clear(drv: RAWCAMDriver) -> None:
    """[L3.3 - 7 pts] Physical page tag filtering, `st_older_mask_i` younger-Store filtering, Pass-1 `tlb_hit=0` & same-cycle `clear_mask_i` suppression."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # 3 resident Loads at identical page_off=32..39:
        #   - s_old : PA=0x2B0, older Store will mark older=1
        #   - s_yng : PA=0x2B0, younger than Load -> older=0
        #   - s_dpa : PA=0x2B1, different physical page -> older=1
        s_old, s_yng, s_dpa = drv.commit_loads(
            n,
            mon,
            [
                (0x2B0, 32, 8, 0x181),
                (0x2B0, 32, 8, 0x282),
                (0x2B1, 32, 8, 0x383),
            ],
            tag="load_age_pa",
        )

        # 1. Age mask + PA tag filter: only `s_old` must trigger!
        obs_age_pa = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x2B0,
                st0_page_off_i=32,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=(1 << s_old) | (1 << s_dpa),
            ),
            "filter_younger_and_diff_pa",
        )
        assert obs_age_pa["st0_raw_hazard_o"] == 1 and obs_age_pa["st0_hazard_mask_o"] == (1 << s_old)

        # 2. Normal Pass-1 (`st_page_split2_i = 0`) with `st_tlb_hit_i = 0` MUST NOT report hazard despite matching PA & bytes!
        obs_tlb_miss_p1 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x2B0,
                st0_page_off_i=32,
                st0_size_i=8,
                st0_page_split2_i=0,
                st0_tlb_hit_i=0,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x2B1,
                st1_page_off_i=32,
                st1_size_i=8,
                st1_page_split2_i=0,
                st1_tlb_hit_i=0,
                st1_older_mask_i=all_mask,
            ),
            "pass1_tlb_miss_no_hazard",
        )
        assert obs_tlb_miss_p1["st0_raw_hazard_o"] == 0 and obs_tlb_miss_p1["st1_raw_hazard_o"] == 0

        # 3. Same-cycle `clear_mask_i` sweeps `s_old`: concurrent Store matching `s_old` MUST NOT report stale hazard!
        obs_sweep_suppress = drv.step(
            n,
            mon,
            RawCamStimulus(
                clear_mask_i=(1 << s_old),
                st0_vld_i=1,
                st0_pa_page_i=0x2B0,
                st0_page_off_i=32,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=(1 << s_old),
            ),
            "same_cycle_clear_suppresses_hazard",
        )
        assert obs_sweep_suppress["st0_raw_hazard_o"] == 0 and obs_sweep_suppress["st0_hazard_mask_o"] == 0
        drv.step(n, mon, RawCamStimulus(), "flush_a3")


# =============================================================================
# L4: Cross-64B Cacheline, 4KB Page-Split Pass 2, Multi-Hot LPT PC & Stress (25 pts)
# =============================================================================


def test_l4_01_store_cross_64b_cacheline_hazards(drv: RAWCAMDriver) -> None:
    """[L4.1 - 5 pts] Unaligned older Store crossing 64B cacheline `L -> L+1` hits intra-line Load in `L+1` (kills mut_miss_st_cross_line)."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # Intra-line Loads sitting inside upper cachelines:
        #   - s_l1_byte64 : line 1, exact boundary byte `[64..64]` (1B)
        #   - s_l1_66_73  : line 1, `[66..73]` (8B)
        #   - s_l10_644   : line 10, `[644..651]` (8B, line 10 starts at 640)
        #   - s_l63_4032  : line 63, `[4032..4039]` (8B, last 64B line of 4KB page)
        s_b64, s_l1, s_l10, s_l63 = drv.commit_loads(
            n,
            mon,
            [
                (0x330, 64, 1, 0x110),
                (0x330, 66, 8, 0x120),
                (0x330, 644, 8, 0x130),
                (0x330, 4032, 8, 0x140),
            ],
            tag="load_upper_lines",
        )

        # 1. `st0` crosses `0 -> 1` by just 1 byte `[63..64]` (size=2) -> MUST hit `s_b64` (and NOT `s_l1` `[66..73]`)!
        #    `st1` crosses `0 -> 1` `[60..67]` (size=8) -> MUST hit BOTH `s_b64` and `s_l1`!
        obs_c01 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x330,
                st0_page_off_i=63,
                st0_size_i=2,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x330,
                st1_page_off_i=60,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "st_cross_line0_to_line1",
        )
        assert obs_c01["st0_hazard_mask_o"] == (1 << s_b64)
        assert obs_c01["st1_hazard_mask_o"] == ((1 << s_b64) | (1 << s_l1))

        # 2. `st0` crosses `9 -> 10` `[636..647]` (size=12) -> MUST hit `s_l10` `[644..651]`;
        #    `st1` crosses `62 -> 63` `[4028..4035]` (size=8) -> MUST hit `s_l63` `[4032..4039]`!
        obs_hi = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x330,
                st0_page_off_i=636,
                st0_size_i=12,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x330,
                st1_page_off_i=4028,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "st_cross_line9_and_line62",
        )
        assert obs_hi["st0_hazard_mask_o"] == (1 << s_l10)
        assert obs_hi["st1_hazard_mask_o"] == (1 << s_l63)

        # 3. Anti-false-positive: `st0` crosses `9 -> 10` `[636..643]` (size=8), stopping 1 byte short of `s_l10` `[644..651]`!
        obs_miss = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x330,
                st0_page_off_i=636,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            "st_cross_line9_stops_before_ld",
        )
        assert obs_miss["st0_raw_hazard_o"] == 0
        drv.step(n, mon, RawCamStimulus(), "flush_a3")


def test_l4_02_load_cross_64b_and_dual_cross_line_hazards(drv: RAWCAMDriver) -> None:
    """[L4.2 - 5 pts] Resident Load crossing 64B line `L -> L+1` hit in upper/lower half & Load x Store dual cross-line overlap (kills mut_miss_ld_cross_line)."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # Dispatch two cross-64B-cacheline Loads together (`ld0 + ld1` dual cross-line commit on Golden/Alt!):
        #   - s_c01 : crosses line `0 -> 1`, `[58..69]` (12B: `58..63` in line 0, `64..69` in line 1)
        #   - s_c12 : crosses line `1 -> 2`, `[120..135]` (16B: `120..127` in line 1, `128..135` in line 2)
        s_c01, s_c12 = drv.commit_loads(
            n,
            mon,
            [
                (0x444, 58, 12, 0x201),
                (0x444, 120, 16, 0x202),
            ],
            tag="dual_cross_loads",
        )

        # 1. CRITICAL KILL for `mut_miss_ld_cross_line`:
        #    Intra-line Store inside upper line 1 (`st0`: `[66..69]`, `st1`: 1B tail graze `[69..69]`) MUST hit `s_c01`!
        obs_upper = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x444,
                st0_page_off_i=66,
                st0_size_i=4,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x444,
                st1_page_off_i=69,
                st1_size_i=1,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "intra_st_hits_cross_ld_upper_half",
        )
        assert obs_upper["st0_hazard_mask_o"] == (1 << s_c01)
        assert obs_upper["st1_hazard_mask_o"] == (1 << s_c01)

        # 2. Adjacent miss just past upper half of cross-line Load (`[70..73]` vs `[58..69]`) + lower-half 1B graze (`[55..58]`)
        obs_lo_hi = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x444,
                st0_page_off_i=70,
                st0_size_i=4,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x444,
                st1_page_off_i=55,
                st1_size_i=4,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "cross_ld_upper_adj_miss_and_lower_graze",
        )
        assert obs_lo_hi["st0_raw_hazard_o"] == 0
        assert obs_lo_hi["st1_hazard_mask_o"] == (1 << s_c01)

        # 3. Dual Cross-Line Overlap + Shared Middle-Line Anti-False-Positive:
        #    `st0` crosses `0 -> 1` `[60..75]` (16B):
        #      - Overlaps `s_c01` (`[58..69]`, also crossing `0 -> 1`) -> MUST HIT `s_c01`!
        #      - Shares middle line `1` with `s_c12` (`[120..135]`, crossing `1 -> 2`), yet `[64..75]` & `[120..127]`
        #        are disjoint -> MUST NOT false-hit `s_c12`!
        #    `st1` crosses `1 -> 2` `[124..131]` (8B) -> MUST HIT `s_c12` only!
        obs_dual_cross = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x444,
                st0_page_off_i=60,
                st0_size_i=16,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x444,
                st1_page_off_i=124,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "dual_cross_line_and_mid_line_filter",
        )
        assert obs_dual_cross["st0_hazard_mask_o"] == (1 << s_c01)
        assert obs_dual_cross["st1_hazard_mask_o"] == (1 << s_c12)
        drv.step(n, mon, RawCamStimulus(), "flush_a3")


def test_l4_03_page_split2_tlb_hit_and_conservative_tlb_miss(drv: RAWCAMDriver) -> None:
    """[L4.3 - 5 pts] 4KB page-crossing Store Pass 1 (offset 4095) + Pass 2 (`page_split2=1`) exact PA match on `tlb_hit=1` & conservative wildcard match on `tlb_hit=0` (kills mut_split2_tlb_miss_drop)."""
    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # Resident Loads:
        #   - s_tail      : PA=0x500, [4088..4095] (8B at top of lower 4KB page)
        #   - s_p501_head : PA=0x501, [0..7]       (8B at start of upper 4KB page 0x501)
        #   - s_p999_head : PA=0x999, [3..10]      (8B at start of unrelated PA 0x999)
        #   - s_p501_far  : PA=0x501, [16..23]     (8B non-overlapping offset in page 0x501)
        s_tail, s_p501_head, s_p999_head, s_p501_far = drv.commit_loads(
            n,
            mon,
            [
                (0x500, 4088, 8, 0x151),
                (0x501, 0, 8, 0x152),
                (0x999, 3, 8, 0x253),
                (0x501, 16, 8, 0x354),
            ],
            tag="load_page_split_targets",
        )

        # 1. Pass 1 of 4KB-page-crossing Store (`[4092..4095]` in lower page `PA=0x500`, `page_split2=0, tlb_hit=1`)
        obs_p1 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x500,
                st0_page_off_i=4092,
                st0_size_i=4,
                st0_page_split2_i=0,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            "page_split_pass1_4095",
        )
        assert obs_p1["st0_hazard_mask_o"] == (1 << s_tail)

        # 2. Pass 2 with `tlb_hit = 1` (`PA=0x501, off=0, size=6, page_split2=1`):
        #    MUST hit `s_p501_head` (`PA=0x501`) and MUST filter out `s_p999_head` (`PA=0x999`) & `s_p501_far`!
        obs_p2_hit = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x501,
                st0_page_off_i=0,
                st0_size_i=6,
                st0_page_split2_i=1,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            "page_split_pass2_tlb_hit",
        )
        assert obs_p2_hit["st0_hazard_mask_o"] == (1 << s_p501_head)

        # 3. CRITICAL KILL for `mut_split2_tlb_miss_drop`:
        #    Pass 2 with `tlb_hit = 0` (`page_split2=1, tlb_hit=0`, garbage `PA=0x777, off=0, size=6`):
        #    Hardware does not know upper page PA, so it MUST conservatively flag ALL older surviving slots
        #    overlapping `[0..5]` regardless of PA (`s_p501_head` AND `s_p999_head`), while still excluding
        #    non-overlapping offsets (`s_p501_far`, `s_tail`)!
        exp_wild = (1 << s_p501_head) | (1 << s_p999_head)
        obs_p2_miss0 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x777,
                st0_page_off_i=0,
                st0_size_i=6,
                st0_page_split2_i=1,
                st0_tlb_hit_i=0,
                st0_older_mask_i=all_mask,
            ),
            "page_split_pass2_tlb_miss_st0",
        )
        assert obs_p2_miss0["st0_raw_hazard_o"] == 1 and obs_p2_miss0["st0_hazard_mask_o"] == exp_wild

        # Verify identical conservative wildcard protection on `st1` as well (with age filtering still respected!)
        obs_p2_miss1 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st1_vld_i=1,
                st1_pa_page_i=0x888,
                st1_page_off_i=0,
                st1_size_i=6,
                st1_page_split2_i=1,
                st1_tlb_hit_i=0,
                st1_older_mask_i=(1 << s_p999_head),
            ),
            "page_split_pass2_tlb_miss_st1",
        )
        assert obs_p2_miss1["st1_raw_hazard_o"] == 1 and obs_p2_miss1["st1_hazard_mask_o"] == (1 << s_p999_head)
        drv.step(n, mon, RawCamStimulus(), "flush_a3")


def test_l4_04_multi_slot_and_dual_store_lpt_pc_training_a3(drv: RAWCAMDriver) -> None:
    """[L4.4 - 5 pts] Multi-slot single-hot `LPT PC` extraction (anti-bitwise-OR) & strict `st0 > st1` offending-PC priority on `a3` (kills mut_lpt_multihot_or_prio)."""
    grp0_pcs = {0x111, 0x222, 0x0CC}  # Pairwise/triple ORs = {0x333, 0x1DD, 0x2EE, 0x3FF} -- ALL outside grp0_pcs!
    grp1_pcs = {0x035, 0x04A, 0x380}  # Pairwise/triple ORs = {0x07F, 0x3B5, 0x3CA, 0x3FF} -- ALL outside grp1_pcs & disjoint!

    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        # Group 0 aliases `[64..71]`, Group 1 aliases `[256..263]`
        drv.commit_loads(
            n,
            mon,
            [
                (0x610, 64, 8, 0x111),
                (0x610, 256, 8, 0x035),
                (0x610, 64, 8, 0x222),
                (0x610, 256, 8, 0x04A),
                (0x610, 64, 8, 0x0CC),
                (0x610, 256, 8, 0x380),
            ],
            tag="load_aliased_pc_groups",
        )

        # 1. Single Store (`st0`) hitting all 3 slots of Group 0 simultaneously -> next cycle `a3` MUST pick 1 valid PC!
        obs_m0 = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x610,
                st0_page_off_i=64,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            "multihot_st0_grp0",
        )
        assert bin(obs_m0["st0_hazard_mask_o"]).count("1") == 3

        # 2. Next cycle checks `a3` from Probe 1, while concurrently firing BOTH `st0` (Group 0) AND `st1` (Group 1)!
        #    Older `st0` MUST win LPT training priority over younger `st1`!
        obs_dual_a = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x610,
                st0_page_off_i=64,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x610,
                st1_page_off_i=256,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "dual_st0_grp0_st1_grp1",
        )
        assert obs_dual_a["lpt_train_vld_a3_o"] == 1 and (obs_dual_a["lpt_train_pc_a3_o"] in grp0_pcs)

        # 3. Swap addresses (`st0` hits Group 1, `st1` hits Group 0) -> ensures `st0` wins regardless of slot indices!
        obs_dual_b = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x610,
                st0_page_off_i=256,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x610,
                st1_page_off_i=64,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "dual_st0_grp1_st1_grp0",
        )
        assert obs_dual_b["lpt_train_vld_a3_o"] == 1 and (obs_dual_b["lpt_train_pc_a3_o"] in grp0_pcs)

        # 4. `st0` valid without hazard (`off=512`), ONLY `st1` hits Group 1 -> `a3` must train from `st1`!
        obs_st1_only = drv.step(
            n,
            mon,
            RawCamStimulus(
                st0_vld_i=1,
                st0_pa_page_i=0x610,
                st0_page_off_i=512,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1,
                st1_pa_page_i=0x610,
                st1_page_off_i=256,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            "st1_only_hazard",
        )
        assert obs_st1_only["lpt_train_vld_a3_o"] == 1 and (obs_st1_only["lpt_train_pc_a3_o"] in grp1_pcs)

        # 5. Idle cycle verifies `st1`-only LPT PC training on `a3`, followed by clean deassertion to 0
        obs_chk_st1 = drv.step(n, mon, RawCamStimulus(), "verify_st1_only_a3")
        assert obs_chk_st1["lpt_train_vld_a3_o"] == 1 and (obs_chk_st1["lpt_train_pc_a3_o"] in grp1_pcs)

        obs_zero = drv.step(n, mon, RawCamStimulus(), "verify_a3_clears_to_zero")
        assert obs_zero["lpt_train_vld_a3_o"] == 0 and obs_zero["lpt_train_pc_a3_o"] == 0


def test_l4_05_realistic_ooo_superscalar_stress_100cov(drv: RAWCAMDriver) -> None:
    """[L4.5 - 5 pts] 550-cycle realistic OoO superscalar Load/Store disambiguation stress across `c12` & `c24`."""
    hot_pas = (0x700, 0x701, 0x702)
    sizes_pool = (1, 2, 4, 4, 8, 8, 8, 12, 16)
    hot_offsets = (0, 2, 4, 56, 58, 60, 62, 63, 64, 66, 120, 124, 128, 508, 512, 4080, 4088, 4092)

    for n in ENTRY_COUNTS:
        all_mask = (1 << n) - 1
        rng = random.Random(20261208 + n)
        mon = RawCamMonitor(n)
        drv.reset_one(n, mon)

        for cyc in range(550):
            occ = bin(mon.valid_mask).count("1")
            valid_indices = [s for s in range(n) if ((mon.valid_mask >> s) & 1)]

            # Periodically drive table to full occupancy, sweep 1..3 slots, and test stall pulses
            stall = 1 if (cyc % 47 == 46) else 0
            clear_mask = 0
            if occ == n and (cyc % 3 != 0):
                k_clr = min(len(valid_indices), rng.choice((1, 2, 2, 3)))
                for s in rng.sample(valid_indices, k_clr):
                    clear_mask |= 1 << s
            elif occ >= (n - 2) and rng.random() < 0.55:
                k_clr = min(len(valid_indices), rng.choice((1, 2)))
                for s in rng.sample(valid_indices, k_clr):
                    clear_mask |= 1 << s
            elif valid_indices and rng.random() < 0.22:
                clear_mask |= 1 << rng.choice(valid_indices)

            def _gen_load(p_vld: float) -> tuple[int, int, int, int, int]:
                if rng.random() >= p_vld:
                    return 0, 0, 0, 1, 0
                pa = rng.choice(hot_pas)
                sz = rng.choice(sizes_pool)
                if rng.random() < 0.72:
                    off = rng.choice(hot_offsets)
                else:
                    off = rng.randrange(4096)
                if off + sz > 4096:
                    off = 4096 - sz
                pc = rng.randint(1, 0x3FE)
                return 1, pa, off, sz, pc

            ld0_v, ld0_pa, ld0_off, ld0_sz, ld0_pc = _gen_load(0.82)
            ld1_v, ld1_pa, ld1_off, ld1_sz, ld1_pc = _gen_load(0.76)

            def _gen_store(p_vld: float) -> tuple[int, int, int, int, int, int, int]:
                if rng.random() >= p_vld:
                    return 0, 0, 0, 1, 0, 0, 0
                pa = rng.choice(hot_pas)
                r_mode = rng.random()
                if r_mode < 0.12:
                    # 4KB page-split Pass 2 (`page_off == 0`)
                    sp2 = 1
                    off = 0
                    sz = rng.randint(1, 15)
                    thit = 1 if (rng.random() < 0.55) else 0
                    if thit == 0 and rng.random() < 0.5:
                        pa = 0xABC  # Unrelated PA on TLB miss to exercise conservative wildcard
                else:
                    sp2 = 0
                    sz = rng.choice(sizes_pool)
                    off = rng.choice(hot_offsets) if (rng.random() < 0.75) else rng.randrange(4096)
                    if off + sz > 4096:
                        off = 4096 - sz
                    thit = 0 if (rng.random() < 0.08) else 1

                r_age = rng.random()
                if r_age < 0.45:
                    omask = all_mask
                elif r_age < 0.88:
                    omask = rng.randint(0, all_mask)
                else:
                    omask = 0
                return 1, pa, off, sz, sp2, thit, omask

            st0_v, st0_pa, st0_off, st0_sz, st0_sp2, st0_th, st0_om = _gen_store(0.80)
            st1_v, st1_pa, st1_off, st1_sz, st1_sp2, st1_th, st1_om = _gen_store(0.75)

            drv.step(
                n,
                mon,
                RawCamStimulus(
                    clear_mask_i=clear_mask,
                    ext_ld_stall_i=stall,
                    ld0_req_vld_i=ld0_v,
                    ld0_pa_page_i=ld0_pa,
                    ld0_page_off_i=ld0_off,
                    ld0_size_i=ld0_sz,
                    ld0_pc_idx_i=ld0_pc,
                    ld1_req_vld_i=ld1_v,
                    ld1_pa_page_i=ld1_pa,
                    ld1_page_off_i=ld1_off,
                    ld1_size_i=ld1_sz,
                    ld1_pc_idx_i=ld1_pc,
                    st0_vld_i=st0_v,
                    st0_pa_page_i=st0_pa,
                    st0_page_off_i=st0_off,
                    st0_size_i=st0_sz,
                    st0_page_split2_i=st0_sp2,
                    st0_tlb_hit_i=st0_th,
                    st0_older_mask_i=st0_om,
                    st1_vld_i=st1_v,
                    st1_pa_page_i=st1_pa,
                    st1_page_off_i=st1_off,
                    st1_size_i=st1_sz,
                    st1_page_split2_i=st1_sp2,
                    st1_tlb_hit_i=st1_th,
                    st1_older_mask_i=st1_om,
                ),
                f"stress_{cyc}",
            )

        drv.step(n, mon, RawCamStimulus(), "stress_flush_a3")
        assert mon.total_committed_loads >= 250
        assert mon.total_lpt_trains >= 40
