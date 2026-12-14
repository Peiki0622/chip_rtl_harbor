"""8-Test Layered Pytest Functional & Multi-Lap Corner Suite for `STIDWrapSuite` (`s12` & `s20`).

Covers:
  - L3 Mainline Ring Allocation, Non-Pow2 Wrap & 4-Stage RMW Drain Sweep (20 pts):
      * `test_l3_01_basic_dual_alloc_and_raw_age_filter` (6.0 pts)
      * `test_l3_02_non_pow2_tail_wrap_zero_and_jump_one` (7.0 pts)  -- kills `mut_wrap_miss_jump_one`
      * `test_l3_03_rmw_4stage_drain_sweep_and_first_wrap` (7.0 pts) -- kills `mut_naive_unsigned_cmp`
  - L4 Multi-Lap Aliasing, 4-Quadrant Wrap, Selective Flush & 600+ Cycle Stress (25 pts):
      * `test_l4_01_over_one_lap_same_phys_slot_anti_alias` (6.0 pts) -- kills 1-bit wrap `mut_1bit_wrap_alias_bug`
      * `test_l4_02_four_quadrant_11_to_00_drain_sweep` (5.0 pts)
      * `test_l4_03_branch_flush_selective_rollback_across_wrap` (5.0 pts) -- kills `mut_flush_kill_survivor`
      * `test_l4_04_concurrent_drain_sweep_and_load_alloc` (4.0 pts) -- kills `mut_concurrent_sweep_drop`
      * `test_l4_05_600cyc_multi_lap_realistic_stress_100cov` (5.0 pts) -- 650+ cycles (35-55+ laps), 56/56 cov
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

from functional_coverage import STIDWrapCoverageCollector  # noqa: E402
from stid_wrap_driver import (  # noqa: E402
    SB_SIZES,
    SCALE_CONFIGS,
    STIDWrapDriver,
    STIDWrapMonitor,
    STIDWrapStimulus,
)

_SESSION_COV = STIDWrapCoverageCollector(SB_SIZES)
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
    d = STIDWrapDriver(wave_dir / f"{request.node.name}.fst", cov=_SESSION_COV, coverage_path=vcov_path)
    try:
        yield d
    finally:
        d.close()
        cov_out = os.environ.get("JUDEBENCH_COV_OUT")
        if cov_out:
            Path(cov_out).parent.mkdir(parents=True, exist_ok=True)
            Path(cov_out).write_text(json.dumps(_SESSION_COV.to_summary(), indent=2) + "\n")


def _dispatch_n_stores(
    drv: STIDWrapDriver,
    sb_size: int,
    mon: STIDWrapMonitor,
    count: int,
    prefer_dual: bool = True,
    tag_prefix: str = "disp",
) -> None:
    """Dispatch `count` stores into front_sb, committing oldest only if front_sb lacks capacity."""
    rem = count
    step_id = 0
    while rem > 0:
        free_base = sb_size - len(mon.front_sb)
        commit_now = 0
        if free_base < min(2 if prefer_dual else 1, rem) and len(mon.front_sb) > 0:
            commit_now = min(2, len(mon.front_sb))
            drv.step(sb_size, mon, STIDWrapStimulus(st_commit_cnt_i=commit_now), f"{tag_prefix}_precomm_{step_id}")
            step_id += 1
            continue

        want_two = prefer_dual and rem >= 2 and (sb_size - len(mon.front_sb)) >= 2
        if want_two:
            fired_dual = False
            for wait_try in range(3):
                obs = drv.step(
                    sb_size,
                    mon,
                    STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1),
                    f"{tag_prefix}_dual_{step_id}_w{wait_try}",
                )
                step_id += 1
                if obs["st_fire_grant_o"] == 1:
                    fired_dual = True
                    break
            if fired_dual:
                rem -= 2
                continue
            # Fallback single-step across tail if candidate permanently rejects dual wrap at tail
        obs1 = drv.step(
            sb_size,
            mon,
            STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=0),
            f"{tag_prefix}_single_{step_id}",
        )
        step_id += 1
        assert obs1["st_fire_grant_o"] == 1
        rem -= 1


def _drain_all_stores(drv: STIDWrapDriver, sb_size: int, mon: STIDWrapMonitor, tag_prefix: str = "drain") -> None:
    """Commit all remaining front_sb stores and step 4-stage RMW pipeline until completely idle."""
    idx = 0
    while len(mon.front_sb) > 0:
        c = min(2, len(mon.front_sb))
        drv.step(sb_size, mon, STIDWrapStimulus(st_commit_cnt_i=c), f"{tag_prefix}_comm_{idx}")
        idx += 1
    for p in range(5):
        drv.step(sb_size, mon, STIDWrapStimulus(), f"{tag_prefix}_pipe_{p}")
    assert mon.total_unwritten_stores == 0
    assert mon.raw_occupancy == 0, f"[SB_SIZE={sb_size}] Expected 0 surviving RAW entries after full drain!"


# =============================================================================
# L3: Mainline Ring Allocation, Non-Pow2 Stepping & 4-Stage RMW Drain (20 pts)
# =============================================================================


def test_l3_01_basic_dual_alloc_and_raw_age_filter(drv: STIDWrapDriver) -> None:
    """[L3.1 - 6 pts] Zero-inflight Load, st0/st1 single & dual alloc, ext_st_stall freeze, same-cycle d4>d2 age, dual-AGU."""
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # 1. Allocate a Load when 0 unwritten stores exist in the system
        obs_ld0 = drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x1100),
            "ld_zero_inflight",
        )
        assert obs_ld0["ld_raw_accept_o"] == 1

        # 2. st0-only dispatch (phys 0), st1-only dispatch (phys 1), dual st0+st1 dispatch (phys 2, 3)
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=0), "st0_only")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=0, st1_req_vld_i=1), "st1_only")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "dual_2_3")

        # 3. External stall `ext_st_stall_i=1` must suppress `st_fire_grant_o` while keeping `st_alloc_can_accept_o=1`
        idx_before_stall = mon.alloc_phys_idx
        obs_stall = drv.step(
            sb,
            mon,
            STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1, ext_st_stall_i=1),
            "ext_stall_hold",
        )
        assert obs_stall["st_alloc_can_accept_o"] == 1 and obs_stall["st_fire_grant_o"] == 0
        assert mon.alloc_phys_idx == idx_before_stall

        # 4. Same-cycle `ld_exec` (d4, older) + `st0_req` (d2, younger -> phys 4):
        #    `ld_same` must wait on phys 0..3, NOT on same-cycle phys 4!
        drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x2222, st0_req_vld_i=1),
            "same_cyc_ld_and_st4",
        )
        # Allocate a second Load with the SAME tag 0x2222 after phys 4 -> now phys 0..3 are older than TWO 0x2222 loads!
        drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x2222),
            "second_ld_same_tag",
        )
        # Allocate a third Load with distinct tag 0x3333
        drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x3333),
            "third_ld_distinct_tag",
        )
        # Dispatch younger store phys 5 (younger than all above loads)
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "younger_st5")

        # 5. Dual AGU query:
        #    - agu0 queries phys 1 (older than both 0x2222 loads -> multi-bit hit!)
        #    - agu1 queries phys 5 (younger than both 0x2222 loads -> miss!)
        obs_split = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=1,
                agu0_tag_i=0x2222,
                agu1_vld_i=1,
                agu1_phys_idx_i=5,
                agu1_tag_i=0x2222,
            ),
            "agu_split_and_multihit",
        )
        assert obs_split["agu0_raw_hazard_o"] == 1 and obs_split["agu1_raw_hazard_o"] == 0
        assert bin(obs_split["agu0_hazard_mask_o"]).count("1") == 2

        # Verify phys 4 (same-cycle store as first 0x2222 load) ONLY hits the second 0x2222 load (1 bit, not 2!),
        # and verify phys 5 against first load's exclusive tag (allocate tag 0x4444 + same-cycle store phys 6)
        drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x4444, st0_req_vld_i=1),
            "same_cyc_ld4444_st6",
        )
        obs_d4_d2 = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=0,
                agu0_tag_i=0x4444,
                agu1_vld_i=1,
                agu1_phys_idx_i=6,
                agu1_tag_i=0x4444,
            ),
            "agu_same_cyc_d4_older_than_d2",
        )
        assert obs_d4_d2["agu0_raw_hazard_o"] == 1 and obs_d4_d2["agu1_raw_hazard_o"] == 0

        # Dual AGU hitting distinct tags simultaneously (0x2222 and 0x3333)
        obs_both = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=2,
                agu0_tag_i=0x2222,
                agu1_vld_i=1,
                agu1_phys_idx_i=3,
                agu1_tag_i=0x3333,
            ),
            "agu_both_hit_distinct",
        )
        assert obs_both["agu0_raw_hazard_o"] == 1 and obs_both["agu1_raw_hazard_o"] == 1

        _drain_all_stores(drv, sb, mon, "l3_01_end")


def test_l3_02_non_pow2_tail_wrap_zero_and_jump_one(drv: STIDWrapDriver) -> None:
    """[L3.2 - 7 pts] Non-pow2 tail stepping: (SB_SIZE-1)+1 -> 0, (SB_SIZE-2)+2 -> 0, (SB_SIZE-1)+2 -> 1 (kills mut_wrap_miss_jump_one)."""
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # Case A: Advance to `SB_SIZE - 1`, then single-step `+1` -> must wrap cleanly to `0`
        _dispatch_n_stores(drv, sb, mon, sb - 1, prefer_dual=True, tag_prefix="to_m1_a")
        assert mon.alloc_phys_idx == sb - 1
        _drain_all_stores(drv, sb, mon, "clr_a")
        assert mon.alloc_phys_idx == sb - 1

        obs_a = drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=0), "m1_plus1_to_0")
        assert obs_a["st_fire_grant_o"] == 1 and obs_a["st0_phys_idx_o"] == sb - 1
        assert mon.alloc_phys_idx == 0

        # Case B: Advance from `0` to `SB_SIZE - 2`, then dual-step `+2` -> must occupy `(SB-2, SB-1)` and wrap to `0`
        _dispatch_n_stores(drv, sb, mon, sb - 2, prefer_dual=True, tag_prefix="to_m2_b")
        assert mon.alloc_phys_idx == sb - 2
        _drain_all_stores(drv, sb, mon, "clr_b")
        assert mon.alloc_phys_idx == sb - 2

        obs_b = {"st_fire_grant_o": 0}
        for w_b in range(3):
            obs_b = drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), f"m2_plus2_to_0_w{w_b}")
            if obs_b["st_fire_grant_o"] == 1:
                break
        assert obs_b["st_fire_grant_o"] == 1
        assert obs_b["st0_phys_idx_o"] == sb - 2 and obs_b["st1_phys_idx_o"] == sb - 1
        assert mon.alloc_phys_idx == 0

        # Case C: Advance from `0` to `SB_SIZE - 1`, then dual-step `+2` -> must occupy `(SB-1, 0)` and jump directly to `1`!
        _dispatch_n_stores(drv, sb, mon, sb - 1, prefer_dual=True, tag_prefix="to_m1_c")
        assert mon.alloc_phys_idx == sb - 1
        _drain_all_stores(drv, sb, mon, "clr_c")
        assert mon.alloc_phys_idx == sb - 1

        obs_c = {"st_fire_grant_o": 0}
        for w_c in range(3):
            obs_c = drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), f"m1_plus2_jump_1_w{w_c}")
            if obs_c["st_fire_grant_o"] == 1:
                break
        if obs_c["st_fire_grant_o"] == 1:
            assert obs_c["st0_phys_idx_o"] == sb - 1 and obs_c["st1_phys_idx_o"] == 0
            assert mon.alloc_phys_idx == 1
        else:
            # Conservative tail single-stepper fallback: step 1 + 1 to reach idx 1
            drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "m1_fallback_0")
            drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "m1_fallback_1")
            assert mon.alloc_phys_idx == 1

        # Immediately dispatch next store ( MUST get phys_idx == 1, catching `mut_wrap_miss_jump_one` which wrongly reset to 0!)
        obs_after = drv.step(
            sb,
            mon,
            STIDWrapStimulus(st0_req_vld_i=1, ld_exec_vld_i=1, ld_exec_tag_i=0x55AA),
            "post_jump1_verify",
        )
        assert obs_after["st_fire_grant_o"] == 1 and obs_after["st0_phys_idx_o"] == 1
        assert mon.alloc_phys_idx == 2

        # Verify AGU hits on both wrapped stores `SB_SIZE - 1` and `0` (older than load) and misses on `1` (younger same-cycle)
        obs_q = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=sb - 1,
                agu0_tag_i=0x55AA,
                agu1_vld_i=1,
                agu1_phys_idx_i=0,
                agu1_tag_i=0x55AA,
            ),
            "agu_wrapped_pair_hit",
        )
        assert obs_q["agu0_raw_hazard_o"] == 1 and obs_q["agu1_raw_hazard_o"] == 1

        obs_q2 = drv.step(
            sb,
            mon,
            STIDWrapStimulus(agu0_vld_i=1, agu0_phys_idx_i=1, agu0_tag_i=0x55AA),
            "agu_post_jump_miss",
        )
        assert obs_q2["agu0_raw_hazard_o"] == 0

        _drain_all_stores(drv, sb, mon, "l3_02_end")


def test_l3_03_rmw_4stage_drain_sweep_and_first_wrap(drv: STIDWrapDriver) -> None:
    """[L3.3 - 7 pts] Exact 4-cycle post-commit RMW lag, multi-slot done_cnt=2 sweep & first wrap age check (kills mut_naive_unsigned_cmp)."""
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # Advance ring near end of lap 00 (`SB_SIZE - 3`) and drain cleanly
        _dispatch_n_stores(drv, sb, mon, sb - 3, prefer_dual=True, tag_prefix="pre_wrap")
        _drain_all_stores(drv, sb, mon, "pre_wrap_clr")
        assert mon.alloc_phys_idx == sb - 3

        # Dispatch Store A at `SB-3` and Load_1 (waiting on Store A), then Store B at `SB-2` and Load_2 (waiting on Store A & B)
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_a_sbm3")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x7701), "ld1_after_a")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_b_sbm2")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x7702), "ld2_after_b")

        # Dispatch Store C at `SB-1` (lap 00 high idx!) and Store D at `0` (lap 01 low idx!), then Load_3 at `{01, 1}`!
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_c_sbm1")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_d_idx0")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x7703), "ld3_lap01_idx1")
        # Dispatch younger Store E at `{01, 1}` and Store F at `{01, 2}`
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "st_ef_lap01")

        # CRITICAL wrap check (kills `mut_naive_unsigned_cmp`!):
        # Store C has high binary phys_idx `SB-1` (lap 00), while Load_3 snapped `nxt_stid = {lap 01, idx 1}` (low binary idx 1)!
        # Store C IS OLDER than Load_3 -> MUST assert hazard=1! Meanwhile Store E (`idx 1`, lap 01) IS YOUNGER -> hazard=0!
        obs_wrap_cmp = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=sb - 1,
                agu0_tag_i=0x7703,
                agu1_vld_i=1,
                agu1_phys_idx_i=1,
                agu1_tag_i=0x7703,
            ),
            "wrap00_to_01_age_cmp",
        )
        assert obs_wrap_cmp["agu0_raw_hazard_o"] == 1 and obs_wrap_cmp["agu1_raw_hazard_o"] == 0

        # Commit Store A & Store B together (`st_commit_cnt_i = 2`):
        # For cycles +1, +2, +3 they are STILL in the 4-stage RMW pipeline (`st_l1d_done_cnt_o == 0`), so Load_1 & Load_2 MUST remain valid!
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=2), "commit_ab_t0")
        for lag_cyc in (1, 2, 3):
            obs_lag = drv.step(sb, mon, STIDWrapStimulus(), f"rmw_lag_{lag_cyc}")
            assert obs_lag["st_l1d_done_cnt_o"] == 0
            assert mon.raw_occupancy == 3

        # On cycle +4 (`st_l1d_done_cnt_o == 2`), BOTH Load_1 (0x7701) and Load_2 (0x7702) sweep simultaneously!
        # Simultaneously query younger Store E (`phys=1`) with swept tag `0x7701` -> zero stale hazard!
        obs_sweep = drv.step(
            sb,
            mon,
            STIDWrapStimulus(agu0_vld_i=1, agu0_phys_idx_i=1, agu0_tag_i=0x7701),
            "rmw_done2_sweep_t4",
        )
        assert obs_sweep["st_l1d_done_cnt_o"] == 2
        assert obs_sweep["agu0_raw_hazard_o"] == 0
        assert mon.raw_occupancy == 1  # Load_3 still waiting on Store C & D!

        _drain_all_stores(drv, sb, mon, "l3_03_end")


# =============================================================================
# L4: >1-Lap Same-Slot Anti-Alias, 4-Quadrant Sweep/Flush & 600+ Cyc Stress (25 pts)
# =============================================================================


def test_l4_01_over_one_lap_same_phys_slot_anti_alias(drv: STIDWrapDriver) -> None:
    """[L4.1 - 6 pts] >SB_SIZE unwritten stores in flight (front SB + 4-stage RMW pipe) reusing identical phys_idx.

    Deterministically kills 1-bit Wrap (`mut_1bit_wrap_alias_bug`) in BOTH directions:
      1. False-positive alias: next-lap younger stores reusing `phys_idx in {0,1,2,3}` while older stores from
         `phys_idx in {0,1,2,3}` are still traversing the 4-stage RMW pipeline (unwritten > SB_SIZE);
      2. False-negative alias: older uncommitted front-SB store (`phys_idx = 4`) vs younger Load allocated when
         total unwritten span reaches `SB_SIZE + 4` (> half of 1-bit wrap modulus `2 * SB_SIZE`).
    """
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # 1. Dispatch oldest Store at `phys=0`, then register `Load_Old` (tag=0xBEEF, waiting ONLY on `phys=0`, nxt_idx=1)
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "lap0_st_phys0")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xBEEF), "load_old_wait_phys0")

        # 2. Fill remaining `SB_SIZE - 1` slots (`phys = 1 .. SB_SIZE-1`) so front_sb is 100% full (`uncomm == SB_SIZE`)
        _dispatch_n_stores(drv, sb, mon, sb - 1, prefer_dual=True, tag_prefix="fill_lap0")
        assert len(mon.front_sb) == sb and mon.alloc_phys_idx == 0

        # 3. Attempt same-cycle `st_commit_cnt_i=2` + dual dispatch (`phys=0, 1` of lap 1) to exercise full-SB commit bypass!
        #    If candidate lacks commit-bypass (`mut_perf_no_commit_bypass`), dispatch on the immediately following cycle.
        obs_byp1 = drv.step(
            sb,
            mon,
            STIDWrapStimulus(st_commit_cnt_i=2, st0_req_vld_i=1, st1_req_vld_i=1),
            "full_sb_commit2_reusing_0_1",
        )
        if obs_byp1["st_fire_grant_o"] == 0:
            # `mut_perf_no_commit_bypass` path: commit already happened in `obs_byp1`, now allocate `phys=0, 1`
            obs_re1 = drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "fallback_alloc_0_1")
            assert obs_re1["st_fire_grant_o"] == 1

        # Commit 2 more (`phys=2, 3` of lap 0 enter RMW pipe) and reuse `phys=2, 3` in lap 1!
        # Even if fallback took 1 extra cycle, `phys=0, 1` of lap 0 are at most in RMW stage 2 (still NOT drained!)
        obs_byp2 = drv.step(
            sb,
            mon,
            STIDWrapStimulus(st_commit_cnt_i=2, st0_req_vld_i=1, st1_req_vld_i=1),
            "commit2_reusing_2_3",
        )
        if obs_byp2["st_fire_grant_o"] == 0:
            obs_re2 = drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "fallback_alloc_2_3")
            assert obs_re2["st_fire_grant_o"] == 1

        # Verify we strictly exceed 1 full lap of unwritten stores (`total_unwritten_stores == SB_SIZE + 4 > SB_SIZE`)!
        assert mon.total_unwritten_stores >= sb + 2
        assert mon.raw_occupancy == 1  # `Load_Old` is STILL alive waiting on lap-0 `phys=0` inside RMW pipe!

        # 4. Allocate `Load_Young` (tag=0xCAFE) right now at `alloc_ptr = {lap 1, idx 4}` (span > SB_SIZE from `drain_ptr = {0, 0}`!)
        #    AND in the very same cycle query AGU0 with next-lap `phys=1` (`{lap 1, idx 1}`) against `Load_Old (0xBEEF)`
        #    and AGU1 with next-lap `phys=2` (`{lap 1, idx 2}`) against `Load_Old (0xBEEF)`:
        #    Both `phys=1` and `phys=2` are NEXT-LAP YOUNGER stores (`abs_id > Load_Old.snap`) -> MUST be 0 hazard!
        #    (1-bit wrap aliases `{wrap=1, idx>=1}` against `Load_Old` `{wrap=0, nxt_idx=1}` and falsely fires hazard=1!)
        obs_anti_fp = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                ld_exec_vld_i=1,
                ld_exec_tag_i=0xCAFE,
                agu0_vld_i=1,
                agu0_phys_idx_i=1,
                agu0_tag_i=0xBEEF,
                agu1_vld_i=1,
                agu1_phys_idx_i=2,
                agu1_tag_i=0xBEEF,
            ),
            "anti_alias_next_lap_zero_false_pos",
        )
        assert obs_anti_fp["agu0_raw_hazard_o"] == 0 and obs_anti_fp["agu1_raw_hazard_o"] == 0

        # Also check `phys=0` of lap 1 against `Load_Old (0xBEEF)` (exact same physical slot as the store `Load_Old` waits on!)
        # AND simultaneously check older uncommitted lap-0 store (`phys=4` or `phys=5`) against `Load_Young (0xCAFE)` -> TRUE hazard!
        obs_anti_both = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=0,
                agu0_tag_i=0xBEEF,
                agu1_vld_i=1,
                agu1_phys_idx_i=4,
                agu1_tag_i=0xCAFE,
            ),
            "same_phys0_no_fp_and_old_lap0_true_hit",
        )
        assert obs_anti_both["agu0_raw_hazard_o"] == 0
        assert obs_anti_both["agu1_raw_hazard_o"] == 1

        _drain_all_stores(drv, sb, mon, "l4_01_end")


def test_l4_02_four_quadrant_11_to_00_drain_sweep(drv: STIDWrapDriver) -> None:
    """[L4.2 - 5 pts] Traverse all four 2-bit wrap quadrants (00->01->10->11->00) and verify drain sweep across 11->00."""
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # Advance cleanly through quadrants 00 -> 01 -> 10 -> late quadrant 11 (`3 * sb + (sb - 3)` stores)
        target_pre_boundary = 4 * sb - 3
        _dispatch_n_stores(drv, sb, mon, target_pre_boundary, prefer_dual=True, tag_prefix="march_q11")
        _drain_all_stores(drv, sb, mon, "drain_q11")
        assert (mon.logical_alloc_pos // sb) % 4 == 3
        assert mon.alloc_phys_idx == sb - 3

        # Now place Stores and Loads straddling the 4-lap `11 -> 00` wrap boundary:
        #   - St_Q11_A at `{11, sb-3}`, Load_Q11 (`nxt = {11, sb-2}`)
        #   - St_Q11_B at `{11, sb-2}`, St_Q11_C at `{11, sb-1}`, Load_ZeroCross (`nxt = {00, 0}`)
        #   - St_Q00_D at `{00, 0}`, St_Q00_E at `{00, 1}`, Load_Q00 (`nxt = {00, 2}`)
        #   - St_Q00_F at `{00, 2}`
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_q11_a")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x8801), "ld_q11")
        _dispatch_n_stores(drv, sb, mon, 2, prefer_dual=True, tag_prefix="st_q11_bc_to_00")
        assert (mon.logical_alloc_pos // sb) % 4 == 0 and mon.alloc_phys_idx == 0

        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x8802), "ld_at_00_0")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "st_q00_de")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x8803), "ld_at_00_2")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "st_q00_f")

        # Verify cross-11->00 AGU age comparison: `{11, sb-1}` is older than `ld_at_00_2` (hit), `{00, 2}` is younger (miss)
        obs_cmp = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=sb - 1,
                agu0_tag_i=0x8803,
                agu1_vld_i=1,
                agu1_phys_idx_i=2,
                agu1_tag_i=0x8803,
            ),
            "agu_across_11_to_00",
        )
        assert obs_cmp["agu0_raw_hazard_o"] == 1 and obs_cmp["agu1_raw_hazard_o"] == 0

        # Commit `{11, sb-3}` (1 store), then commit `{11, sb-2}` & `{11, sb-1}` (2 stores -> crosses `11 -> 00` on drain!)
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=1), "comm_q11_a")
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=2), "comm_q11_bc_cross_11_00")
        for p in range(5):
            drv.step(sb, mon, STIDWrapStimulus(), f"wait_11_00_sweep_{p}")

        # `ld_q11` and `ld_at_00_0` MUST be swept when drain_ptr crossed `11 -> 00`, while `ld_at_00_2` MUST survive!
        assert (mon.total_drained_stores // sb) % 4 == 0
        assert mon.raw_occupancy == 1

        _drain_all_stores(drv, sb, mon, "l4_02_end")


def test_l4_03_branch_flush_selective_rollback_across_wrap(drv: STIDWrapDriver) -> None:
    """[L4.3 - 5 pts] Selective `br_flush_vld_i` rollback in-lap, keep=0 full wipe, concurrent with RMW done, and across 11->00 wrap (kills mut_flush_kill_survivor)."""
    for sb in SB_SIZES:
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # 1. Zero-inflight Load + speculative Stores + `br_flush(keep=0)` full front wipe:
        #    Pre-branch zero-inflight Load MUST survive `keep=0`, while post-store speculative Load MUST be killed!
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9001), "pre_zero_ld")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "spec_st_0_1")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9002), "spec_ld_after_st")
        assert mon.raw_occupancy == 2

        drv.step(sb, mon, STIDWrapStimulus(br_flush_vld_i=1, br_keep_uncommitted_cnt_i=0), "flush_keep0")
        assert len(mon.front_sb) == 0 and mon.alloc_phys_idx == 0
        assert mon.raw_occupancy == 1  # `pre_zero_ld` survived!

        # Dispatch & drain 1 store to sweep `pre_zero_ld`, then march to quadrant `11` (`4*sb - 4`)
        _dispatch_n_stores(drv, sb, mon, 4 * sb - 4, prefer_dual=True, tag_prefix="to_q11_flush")
        _drain_all_stores(drv, sb, mon, "clr_q11_flush")
        assert (mon.logical_alloc_pos // sb) % 4 == 3 and mon.alloc_phys_idx == sb - 4

        # 2. Construct active window straddling `11 -> 00` AND concurrent RMW `st_l1d_done`:
        #    - Dispatch 2 stores at `{11, sb-4}` & `{11, sb-3}`, register `Load_InRMW` (`nxt = {11, sb-2}`)
        #    - Dispatch 2 pre-branch stores at `{11, sb-2}` & `{11, sb-1}` (`-> {00, 0}`), register `Load_SurvQ11` (`nxt = {00, 0}`)
        #    - Dispatch 1 pre-branch store at `{00, 0}`, register `Load_SurvQ00` (`nxt = {00, 1}`)
        #    - Dispatch 3 speculative post-branch stores `{00, 1..3}`, register `Load_KillSpec` (`nxt = {00, 4}`)
        _dispatch_n_stores(drv, sb, mon, 2, prefer_dual=True, tag_prefix="q11_comm_pair")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9101), "ld_in_rmw")
        _dispatch_n_stores(drv, sb, mon, 2, prefer_dual=True, tag_prefix="q11_surv_pair")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9102), "ld_surv_at_00_0")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "q00_surv_idx0")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9103), "ld_surv_at_00_1")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1), "q00_spec_1_2")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "q00_spec_3")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x9104), "ld_kill_spec")

        # Commit `{11, sb-4}` (1 store) at T=0, then `{11, sb-3}` (1 store) at T=1 so at T=4 `st_l1d_done_cnt_o == 1`
        # fires on the EXACT SAME CYCLE as `br_flush_vld_i = 1, br_keep_uncommitted_cnt_i = 3` (keeping `{11, sb-2}`, `{11, sb-1}`, `{00, 0}`)!
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=1), "comm_rmw_0")
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=1), "comm_rmw_1")
        drv.step(sb, mon, STIDWrapStimulus(), "comm_rmw_wait2")
        drv.step(sb, mon, STIDWrapStimulus(), "comm_rmw_wait3")

        # At T=4: `st_l1d_done_cnt_o == 1` (`{11, sb-4}` finishes L1D write; `{11, sb-3}` is still in RMW stage3!),
        # and `br_flush_vld_i = 1, keep = 3` keeps uncommitted `{11, sb-2}, {11, sb-1}, {00, 0}` (`reseed_ptr = {00, 1}`)
        # while flushing `{00, 1..3}` and `Load_KillSpec` (`0x9104`)!
        obs_fl = drv.step(
            sb,
            mon,
            STIDWrapStimulus(br_flush_vld_i=1, br_keep_uncommitted_cnt_i=3),
            "flush_across_11_to_00_with_rmw_done",
        )
        assert obs_fl["st_l1d_done_cnt_o"] == 1
        assert len(mon.front_sb) == 3 and mon.alloc_phys_idx == 1
        # `ld_in_rmw`, `ld_surv_at_00_0`, and `ld_surv_at_00_1` MUST ALL SURVIVE (3 entries); `ld_kill_spec` killed!
        assert mon.raw_occupancy == 3

        # Verify surviving older stores `{11, sb-2}` and `{00, 0}` STILL trigger hazards on `0x9102` and `0x9103`!
        obs_surv_q = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=sb - 2,
                agu0_tag_i=0x9102,
                agu1_vld_i=1,
                agu1_phys_idx_i=0,
                agu1_tag_i=0x9103,
            ),
            "verify_survivors_after_wrap_flush",
        )
        assert obs_surv_q["agu0_raw_hazard_o"] == 1 and obs_surv_q["agu1_raw_hazard_o"] == 1

        _drain_all_stores(drv, sb, mon, "l4_03_end")


def test_l4_04_concurrent_drain_sweep_and_load_alloc(drv: STIDWrapDriver) -> None:
    """[L4.4 - 4 pts] Same-cycle `st_l1d_done` drain sweep + `ld_exec_vld_i=1` (partial & full RAW table; kills mut_concurrent_sweep_drop)."""
    for sb in SB_SIZES:
        raw_cap = SCALE_CONFIGS[sb]
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        # Part 1: Non-full RAW table concurrent drain sweep + new Load allocation
        # Dispatch St0 (phys 0), register Old_Load (0xA001), dispatch St1 (phys 1)
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "p1_st0")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xA001), "p1_old_ld")
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "p1_st1")

        # Commit St0; 4 cycles later (`st_l1d_done_cnt_o == 1`) Old_Load sweeps while New_Load (0xA002, waiting on St1) allocates!
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=1), "p1_comm0")
        for w in range(3):
            drv.step(sb, mon, STIDWrapStimulus(), f"p1_wait_{w}")

        obs_conc = drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xA002),
            "p1_same_cycle_sweep_and_alloc",
        )
        assert obs_conc["st_l1d_done_cnt_o"] == 1 and obs_conc["ld_raw_accept_o"] == 1
        assert mon.raw_occupancy == 1

        # Next cycle: St1 (`phys=1`) must miss swept `0xA001` and MUST hit newly allocated `0xA002`!
        obs_chk = drv.step(
            sb,
            mon,
            STIDWrapStimulus(
                agu0_vld_i=1,
                agu0_phys_idx_i=1,
                agu0_tag_i=0xA001,
                agu1_vld_i=1,
                agu1_phys_idx_i=1,
                agu1_tag_i=0xA002,
            ),
            "p1_verify_swept_vs_new",
        )
        assert obs_chk["agu0_raw_hazard_o"] == 0 and obs_chk["agu1_raw_hazard_o"] == 1
        _drain_all_stores(drv, sb, mon, "p1_clr")

        # Part 2: 100% FULL `RAW` table (`raw_cap` entries) + same-cycle `st_l1d_done` sweep bypass allocation!
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "p2_st_early")
        # Allocate 2 loads waiting ONLY on `p2_st_early`
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xB000), "p2_ld_0")
        drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xB001), "p2_ld_1")
        # Dispatch `p2_st_late` and fill the remaining `raw_cap - 2` RAW slots waiting on `p2_st_late`
        drv.step(sb, mon, STIDWrapStimulus(st0_req_vld_i=1), "p2_st_late")
        for i in range(2, raw_cap):
            obs_f = drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xB000 + i), f"p2_fill_{i}")
            assert obs_f["ld_raw_accept_o"] == 1
        assert mon.raw_occupancy == raw_cap

        # While full with `st_l1d_done_cnt_o == 0`, an extra Load MUST be rejected (`ld_raw_accept_o == 0`)
        obs_full_rej = drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xDEAD), "p2_full_reject")
        assert obs_full_rej["ld_raw_accept_o"] == 0

        # Commit `p2_st_early`; 4 cycles later `p2_ld_0` & `p2_ld_1` sweep from the full table while `ld_byp` (0xBEEF) arrives!
        drv.step(sb, mon, STIDWrapStimulus(st_commit_cnt_i=1), "p2_comm_early")
        for w in range(3):
            drv.step(sb, mon, STIDWrapStimulus(), f"p2_wait_{w}")

        obs_full_byp = drv.step(
            sb,
            mon,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xBEEF),
            "p2_full_raw_sweep_bypass",
        )
        assert obs_full_byp["st_l1d_done_cnt_o"] == 1
        if obs_full_byp["ld_raw_accept_o"] == 0:
            # `mut_perf_no_sweep_bypass` rejects on sweep cycle and accepts on next cycle
            obs_retry = drv.step(sb, mon, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0xBEEF), "p2_fallback_alloc")
            assert obs_retry["ld_raw_accept_o"] == 1

        _drain_all_stores(drv, sb, mon, "l4_04_end")


def test_l4_05_600cyc_multi_lap_realistic_stress_100cov(drv: STIDWrapDriver) -> None:
    """[L4.5 - 5 pts] 650-cycle realistic superscalar multi-lap stress (>35-55 laps) converging to 56/56 functional coverage."""
    tag_pool = [0x1010, 0x2020, 0x3030, 0x4040, 0x5050, 0x6060]

    for sb in SB_SIZES:
        raw_cap = SCALE_CONFIGS[sb]
        rng = random.Random(20261208 + sb)
        mon = STIDWrapMonitor(sb)
        drv.reset_one(sb, mon)

        for cyc in range(650):
            uncomm = len(mon.front_sb)
            raw_occ = mon.raw_occupancy

            # Periodic selective branch flush (~every 75-95 cycles when front_sb has uncommitted entries)
            do_flush = (uncomm >= 2) and (cyc % 83 == 82 or rng.random() < 0.025)
            if do_flush:
                keep_k = 0 if (rng.random() < 0.25) else rng.randint(1, uncomm - 1)
                elig_flush = mon.valid_agu_phys_map(commit_cnt=0, br_flush=1, keep_cnt=keep_k)
                a0_v = 1 if (elig_flush and rng.random() < 0.5) else 0
                a0_idx = rng.choice(list(elig_flush.keys())) if a0_v else 0
                a0_t = rng.choice(tag_pool) if a0_v else 0
                drv.step(
                    sb,
                    mon,
                    STIDWrapStimulus(
                        br_flush_vld_i=1,
                        br_keep_uncommitted_cnt_i=keep_k,
                        agu0_vld_i=a0_v,
                        agu0_phys_idx_i=a0_idx,
                        agu0_tag_i=a0_t,
                    ),
                    f"stress_flush_{cyc}",
                )
                continue

            # Commit policy: aggressively drive full-SB + commit-2 bypass bursts as well as partial drains
            if uncomm == sb:
                commit_cnt = 2 if rng.random() < 0.80 else 1
            elif uncomm >= 2 and (raw_occ >= raw_cap - 1 or rng.random() < 0.55):
                commit_cnt = 2 if rng.random() < 0.72 else 1
            elif uncomm == 1 and (raw_occ >= raw_cap - 1 or rng.random() < 0.45):
                commit_cnt = 1
            else:
                commit_cnt = 0

            # Store dispatch request generation (high dual-issue pressure to spin 35-55+ laps!)
            r_mode = rng.random()
            if r_mode < 0.72:
                st0, st1 = 1, 1
            elif r_mode < 0.84:
                st0, st1 = 1, 0
            elif r_mode < 0.92:
                st0, st1 = 0, 1
            else:
                st0, st1 = 0, 0

            ext_stall = 1 if (rng.random() < 0.04) else 0
            ld_vld = 1 if (rng.random() < 0.62) else 0
            ld_tag = rng.choice(tag_pool) if ld_vld else 0

            # Dual AGU traffic querying active uncommitted front_sb entries not retiring this cycle
            elig_agu = list(mon.valid_agu_phys_map(commit_cnt=commit_cnt, br_flush=0, keep_cnt=0).keys())
            a0_v = 1 if (elig_agu and rng.random() < 0.75) else 0
            a1_v = 1 if (elig_agu and rng.random() < 0.75) else 0
            a0_idx = rng.choice(elig_agu) if a0_v else 0
            a1_idx = rng.choice(elig_agu) if a1_v else 0
            live_raw_tags = [e.tag for e in mon.raw_slots if e is not None]
            a0_t = (rng.choice(live_raw_tags) if (live_raw_tags and rng.random() < 0.7) else rng.choice(tag_pool)) if a0_v else 0
            a1_t = (rng.choice(live_raw_tags) if (live_raw_tags and rng.random() < 0.7) else rng.choice(tag_pool)) if a1_v else 0

            drv.step(
                sb,
                mon,
                STIDWrapStimulus(
                    st0_req_vld_i=st0,
                    st1_req_vld_i=st1,
                    ext_st_stall_i=ext_stall,
                    st_commit_cnt_i=commit_cnt,
                    ld_exec_vld_i=ld_vld,
                    ld_exec_tag_i=ld_tag,
                    agu0_vld_i=a0_v,
                    agu0_phys_idx_i=a0_idx,
                    agu0_tag_i=a0_t,
                    agu1_vld_i=a1_v,
                    agu1_phys_idx_i=a1_idx,
                    agu1_tag_i=a1_t,
                ),
                f"stress_{cyc}",
            )

        assert mon.total_dispatched_stores >= 30 * sb, (
            f"[SB_SIZE={sb}] Expected >= 30 laps ({30 * sb} stores), got {mon.total_dispatched_stores}"
        )
        _drain_all_stores(drv, sb, mon, "l4_05_end")
