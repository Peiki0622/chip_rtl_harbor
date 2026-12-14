#!/usr/bin/env python3
"""Cycle-Accurate Microarchitectural Performance Suite (`perf_verification.py`)
for `task-easy-01-ring-id-wrap` across `s12` (SB=12, RAW=8) & `s20` (SB=20, RAW=16),
with the monotonic 64-bit `abs_id` ground-truth referee active on every cycle:

  1. `perf_01_full_sb_commit_bypass_dual_stream` (3.5 pts):
     Full front-end SB (`uncomm == SB_SIZE`) lockstep `st_commit_cnt_i = 2` + dual Store dispatch stream
     (Golden/Alt = 2.0000 st/cyc vs `mut_perf_no_commit_bypass` = 1.0000 st/cyc).
  2. `perf_02_full_raw_sweep_bypass_load_stream` (3.5 pts):
     Full `RAW` table (`occ == RAW_ENTRIES`) continuous `st_l1d_done` drain-sweep + same-cycle Load allocation stream
     (Golden/Alt = 1.0000 ld/cyc vs `mut_perf_no_sweep_bypass` = 0.8000 ld/cyc).
  3. `perf_03_tail_cross_dual_step_and_mixed_ipc` (3.0 pts):
     Odd-track (`1 -> 3 -> ... -> SB_SIZE-1 -> 1`) continuous cross-tail dual Store dispatch + 240-cycle realistic
     mixed Store/Load/AGU/Flush LSU workload (exposes `mut_perf_tail_single_step` tail bubble penalty).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from stid_wrap_driver import (  # noqa: E402
    SB_SIZES,
    SCALE_CONFIGS,
    STIDWrapDriver,
    STIDWrapMonitor,
    STIDWrapStimulus,
)
from test_stid_wrap_stages import _dispatch_n_stores, _drain_all_stores  # noqa: E402


def bench_01_full_sb_commit_bypass(drv: STIDWrapDriver, sb_size: int, measure_cycles: int = 180) -> dict:
    """Measure steady-state Store dispatch rate (st/cyc) at full front-end SB with same-cycle `st_commit_cnt_i=2`."""
    mon = STIDWrapMonitor(sb_size)
    drv.reset_one(sb_size, mon)

    # Warmup: fill front_sb to 100% capacity (`SB_SIZE`, starting at even index 0 so `alloc_phys_idx == 0`)
    _dispatch_n_stores(drv, sb_size, mon, sb_size, prefer_dual=True, tag_prefix="p1_warm")
    assert len(mon.front_sb) == sb_size and mon.alloc_phys_idx == 0

    start_dispatched = mon.total_dispatched_stores
    for cyc in range(measure_cycles):
        # Full-window lockstep ROB commit: ROB retires oldest pair whenever front SB is full
        commit_now = 2 if len(mon.front_sb) == sb_size else 0
        drv.step(
            sb_size,
            mon,
            STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1, st_commit_cnt_i=commit_now),
            f"p1_meas_{cyc}",
        )

    dispatched_delta = mon.total_dispatched_stores - start_dispatched
    st_per_cyc = round(dispatched_delta / measure_cycles, 4)
    _drain_all_stores(drv, sb_size, mon, "p1_drain")
    return {
        "cycles": measure_cycles,
        "dispatched_stores": dispatched_delta,
        "stores_per_cycle": st_per_cyc,
    }


def bench_02_full_raw_sweep_bypass(drv: STIDWrapDriver, sb_size: int, measure_cycles: int = 160) -> dict:
    """Measure steady-state Load RAW registration rate (ld/cyc) at full `RAW_ENTRIES` under 4-stage RMW drain sweep."""
    raw_cap = SCALE_CONFIGS[sb_size]
    mon = STIDWrapMonitor(sb_size)
    drv.reset_one(sb_size, mon)

    # Warmup: seed 1 oldest store, then pair 1 Load + 1 Store per cycle while starting `st_commit_cnt_i=1`
    # exactly 4 cycles before RAW reaches full capacity (`raw_cap`), so `st_l1d_done_cnt_o == 1` arrives
    # on the exact cycle `raw_occ == raw_cap`!
    drv.step(sb_size, mon, STIDWrapStimulus(st0_req_vld_i=1), "p2_seed_st0")
    for t in range(raw_cap):
        c_cnt = 1 if t >= (raw_cap - 4) else 0
        obs_w = drv.step(
            sb_size,
            mon,
            STIDWrapStimulus(
                ld_exec_vld_i=1,
                ld_exec_tag_i=0x4000 + t,
                st0_req_vld_i=1,
                st_commit_cnt_i=c_cnt,
            ),
            f"p2_warm_{t}",
        )
        assert obs_w["ld_raw_accept_o"] == 1
    assert mon.raw_occupancy == raw_cap

    start_loads = mon.total_accepted_loads
    for cyc in range(measure_cycles):
        # Probe whether DUT accepts the incoming Load on this cycle (note: same-cycle st0/st_commit do not affect ld_raw_accept_o)
        probe = drv.peek_comb(
            sb_size,
            STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=0x6000 + (cyc & 0xFF)),
        )
        will_accept_ld = probe["ld_raw_accept_o"] == 1
        drv.step(
            sb_size,
            mon,
            STIDWrapStimulus(
                ld_exec_vld_i=1,
                ld_exec_tag_i=0x6000 + (cyc & 0xFF),
                st0_req_vld_i=1 if will_accept_ld else 0,
                st_commit_cnt_i=1 if (will_accept_ld and len(mon.front_sb) >= 1) else 0,
            ),
            f"p2_meas_{cyc}",
        )

    loads_delta = mon.total_accepted_loads - start_loads
    ld_per_cyc = round(loads_delta / measure_cycles, 4)
    _drain_all_stores(drv, sb_size, mon, "p2_drain")
    return {
        "cycles": measure_cycles,
        "accepted_loads": loads_delta,
        "loads_per_cycle": ld_per_cyc,
    }


def bench_03_tail_cross_and_mixed_ipc(drv: STIDWrapDriver, sb_size: int) -> dict:
    """Part A: Odd-track (`1 -> 3 -> ... -> SB_SIZE-1 -> 1`) cross-tail dual Store throughput (160 cycles, mid-occupancy).
    Part B: 240-cycle realistic mixed Store + Load + Dual-AGU + Selective Flush superscalar LSU IPC.
    """
    # --- Part A: Odd-track cross-tail dual Store stream (mid-occupancy, no full-SB stall) ---
    mon_a = STIDWrapMonitor(sb_size)
    drv.reset_one(sb_size, mon_a)

    # Offset pointer by +1 to odd index `1` so continuous `+2` stepping hits `SB_SIZE - 1` on EVERY single lap!
    drv.step(sb_size, mon_a, STIDWrapStimulus(st0_req_vld_i=1), "p3a_odd_seed")
    assert mon_a.alloc_phys_idx == 1

    odd_cycles = 160
    start_st_a = mon_a.total_dispatched_stores
    tail_hold_streak = 0
    for cyc in range(odd_cycles):
        # Keep front_sb around half-full so non-bypass designs never hit full-window stall here
        c_cnt = 2 if len(mon_a.front_sb) >= 4 else (1 if len(mon_a.front_sb) >= 3 else 0)
        if tail_hold_streak >= 3:
            # Fallback only if a candidate permanently refuses dual wrap even after 3 hold cycles
            obs_s = drv.step(
                sb_size,
                mon_a,
                STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=0, st_commit_cnt_i=c_cnt),
                f"p3a_split_{cyc}",
            )
            if obs_s["st_fire_grant_o"] == 1 and mon_a.alloc_phys_idx == 1:
                tail_hold_streak = 0
        else:
            obs_d = drv.step(
                sb_size,
                mon_a,
                STIDWrapStimulus(st0_req_vld_i=1, st1_req_vld_i=1, st_commit_cnt_i=c_cnt),
                f"p3a_dual_{cyc}",
            )
            if obs_d["st_fire_grant_o"] == 0:
                tail_hold_streak += 1
            else:
                tail_hold_streak = 0

    odd_tail_st_per_cyc = round((mon_a.total_dispatched_stores - start_st_a) / odd_cycles, 4)
    _drain_all_stores(drv, sb_size, mon_a, "p3a_drain")

    # --- Part B: 240-cycle realistic mixed Store + Load + AGU + Branch-Flush superscalar workload ---
    raw_cap = SCALE_CONFIGS[sb_size]
    rng = random.Random(900403 + sb_size)
    mon_b = STIDWrapMonitor(sb_size)
    drv.reset_one(sb_size, mon_b)

    mix_cycles = 240
    tags = [0x1A1A, 0x2B2B, 0x3C3C, 0x4D4D]

    for cyc in range(mix_cycles):
        uncomm = len(mon_b.front_sb)
        if uncomm >= 4 and cyc in (79, 159):
            keep_k = uncomm // 2
            drv.step(
                sb_size,
                mon_b,
                STIDWrapStimulus(br_flush_vld_i=1, br_keep_uncommitted_cnt_i=keep_k),
                f"p3b_flush_{cyc}",
            )
            continue

        if cyc < 120:
            # High-intensity full-window Store burst + speculative Load + AGU phase
            c_cnt = 2 if uncomm == sb_size else (2 if (uncomm >= 2 and mon_b.raw_occupancy == raw_cap) else 0)
            st0, st1 = 1, 1
            ld_v = 1 if (cyc % 2 == 0) else 0
        else:
            # High-intensity full-RAW sweep + continuous Load + single/dual Store phase
            probe_ld = drv.peek_comb(sb_size, STIDWrapStimulus(ld_exec_vld_i=1, ld_exec_tag_i=tags[cyc & 3]))
            ld_v = 1
            if mon_b.raw_occupancy < raw_cap:
                st0, st1 = 1, 0
                c_cnt = 1 if (mon_b.raw_occupancy >= raw_cap - 4 and uncomm >= 1) else 0
            else:
                will_acc = probe_ld["ld_raw_accept_o"] == 1
                st0, st1 = (1, 0) if (will_acc and uncomm < sb_size) else (0, 0)
                c_cnt = 1 if (will_acc and uncomm >= 1) else 0

        ld_t = tags[cyc & 3] if ld_v else 0
        elig = list(mon_b.valid_agu_phys_map(commit_cnt=c_cnt, br_flush=0, keep_cnt=0).keys())
        a0_v = 1 if elig else 0
        a0_idx = rng.choice(elig) if a0_v else 0
        a0_t = tags[(cyc + 1) & 3] if a0_v else 0

        drv.step(
            sb_size,
            mon_b,
            STIDWrapStimulus(
                st0_req_vld_i=st0,
                st1_req_vld_i=st1,
                st_commit_cnt_i=c_cnt,
                ld_exec_vld_i=ld_v,
                ld_exec_tag_i=ld_t,
                agu0_vld_i=a0_v,
                agu0_phys_idx_i=a0_idx,
                agu0_tag_i=a0_t,
            ),
            f"p3b_mix_{cyc}",
        )

    mixed_ipc = round((mon_b.total_dispatched_stores + mon_b.total_accepted_loads) / mix_cycles, 4)
    _drain_all_stores(drv, sb_size, mon_b, "p3b_drain")
    return {
        "odd_tail_dual_stores_per_cycle": odd_tail_st_per_cyc,
        "mixed_lsu_ipc": mixed_ipc,
    }


def run_all_perf(wave_path: Path) -> dict:
    drv = STIDWrapDriver(wave_path, cov=None)
    try:
        p1 = {f"s{sb}": bench_01_full_sb_commit_bypass(drv, sb) for sb in SB_SIZES}
        p2 = {f"s{sb}": bench_02_full_raw_sweep_bypass(drv, sb) for sb in SB_SIZES}
        p3 = {f"s{sb}": bench_03_tail_cross_and_mixed_ipc(drv, sb) for sb in SB_SIZES}
    finally:
        drv.close()

    full_sb_bypass_tp = round(sum(p1[f"s{sb}"]["stores_per_cycle"] for sb in SB_SIZES) / len(SB_SIZES), 4)
    full_raw_bypass_tp = round(sum(p2[f"s{sb}"]["loads_per_cycle"] for sb in SB_SIZES) / len(SB_SIZES), 4)
    tail_cross_dual_tp = round(
        sum(p3[f"s{sb}"]["odd_tail_dual_stores_per_cycle"] for sb in SB_SIZES) / len(SB_SIZES), 4
    )
    mixed_lsu_ipc_avg = round(sum(p3[f"s{sb}"]["mixed_lsu_ipc"] for sb in SB_SIZES) / len(SB_SIZES), 4)

    return {
        "full_sb_commit_bypass_st_per_cyc": full_sb_bypass_tp,
        "full_raw_sweep_bypass_ld_per_cyc": full_raw_bypass_tp,
        "tail_cross_dual_st_per_cyc": tail_cross_dual_tp,
        "mixed_lsu_ipc_avg": mixed_lsu_ipc_avg,
        "by_scale": {
            "perf_01_full_sb_commit_bypass": p1,
            "perf_02_full_raw_sweep_bypass": p2,
            "perf_03_tail_cross_and_mixed": p3,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wave", type=Path, default=Path("/tmp/stid_wrap_perf.fst"))
    args = parser.parse_args()
    rep = run_all_perf(args.wave)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
