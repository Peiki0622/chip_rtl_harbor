#!/usr/bin/env python3
"""Cycle-Accurate Microarchitectural Performance Suite (`perf_verification.py`)
for `task-easy-02-spec-raw-cam` across `c12` (RAW_ENTRIES=12) & `c24` (RAW_ENTRIES=24),
with full physical byte-set (`set`) intersection & `a3` LPT PC verification active on every cycle:

  1. `perf_01_full_window_sweep_reuse` (3.0 pts):
     Steady-state full RAW window where ROB retires 2 slots via `clear_mask_i` on the same cycle
     that 2 new speculative Loads dispatch
     (Golden/Alt = 2.0000 loads/cyc vs `mut_perf_no_sweep_reuse` = 1.0000 loads/cyc).
  2. `perf_02_dual_aligned_superscalar_burst` (3.0 pts):
     Half-full RAW table with >= 6 pre-existing free slots and continuous 2-wide aligned Load issue
     (Golden/Alt = 2.0000 loads/cyc vs `mut_perf_single_ld_alloc` = 1.0000 loads/cyc).
  3. `perf_03_unaligned_cross_64b_vector_stream` (2.5 pts):
     Half-full RAW table with continuous 2-wide unaligned cross-64B-cacheline SIMD/vector Loads
     (Golden/Alt = 2.0000 loads/cyc vs `mut_perf_cross_ld_serialize` = 1.0000 loads/cyc).
  4. `perf_04_mixed_ooo_disambig_workload` (1.5 pts):
     240-cycle realistic OoO superscalar Load/Store disambiguation stream combining high-occupancy
     sweep reuse, 38% cross-cacheline Loads, dual scalar bursts, and dual-port Store CAM probes.
"""

from __future__ import annotations

import argparse
from collections import deque
import json
from pathlib import Path
import random
import sys

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from raw_cam_driver import (  # noqa: E402
    ENTRY_COUNTS,
    RAWCAMDriver,
    RawCamMonitor,
    RawCamStimulus,
    onehot_to_idx,
)


def bench_01_full_window_sweep_reuse(drv: RAWCAMDriver, n: int, measure_cycles: int = 160) -> dict:
    """Full-occupancy RAW window retiring up to 2 oldest slots so 2 slots are freed via `clear_mask_i`."""
    all_mask = (1 << n) - 1
    mon = RawCamMonitor(n)
    drv.reset_one(n, mon)

    init_loads = [(0x110, (i * 16) & 0xFF0, 8, 0x080 + i) for i in range(n)]
    fifo_slots: deque[int] = deque(drv.commit_loads(n, mon, init_loads, tag="p1_prefill"))
    assert len(fifo_slots) == n and mon.valid_mask == all_mask

    start_loads = mon.total_committed_loads
    for cyc in range(measure_cycles):
        pre_free = n - len(fifo_slots)
        need_retire = max(0, 2 - pre_free)
        cmask = 0
        for _ in range(min(need_retire, len(fifo_slots))):
            cmask |= 1 << fifo_slots.popleft()

        off0 = ((2 * cyc) * 16) & 0xFE0
        off1 = ((2 * cyc + 1) * 16) & 0xFE0
        st_off = ((cyc * 32) + 16) & 0xFE0

        obs = drv.step(
            n,
            mon,
            RawCamStimulus(
                clear_mask_i=cmask,
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x110,
                ld0_page_off_i=off0,
                ld0_size_i=8,
                ld0_pc_idx_i=0x100 | (cyc & 0xFF),
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x110,
                ld1_page_off_i=off1,
                ld1_size_i=8,
                ld1_pc_idx_i=0x200 | (cyc & 0xFF),
                st0_vld_i=1,
                st0_pa_page_i=0x110,
                st0_page_off_i=st_off,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            f"p1_{cyc}",
        )
        if obs["ld_fire_grant_o"] == 1:
            if obs["ld0_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld0_slot_oh_o"]))
            if obs["ld1_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld1_slot_oh_o"]))

    drv.step(n, mon, RawCamStimulus(), "p1_flush_a3")
    committed = mon.total_committed_loads - start_loads
    return {
        "cycles": measure_cycles,
        "committed_loads": committed,
        "loads_per_cycle": round(committed / measure_cycles, 4),
    }


def bench_02_dual_aligned_superscalar_burst(drv: RAWCAMDriver, n: int, measure_cycles: int = 160) -> dict:
    """Half-occupancy RAW table (>= 6 pre-existing free slots) sustaining 2-wide aligned scalar Loads."""
    all_mask = (1 << n) - 1
    half = n // 2
    mon = RawCamMonitor(n)
    drv.reset_one(n, mon)

    init_loads = [(0x220, (i * 16) & 0xFF0, 8, 0x090 + i) for i in range(half)]
    fifo_slots: deque[int] = deque(drv.commit_loads(n, mon, init_loads, tag="p2_prefill"))
    assert len(fifo_slots) == half

    start_loads = mon.total_committed_loads
    for cyc in range(measure_cycles):
        # Keep occupancy hovering around `half` so `>= n - half` (>= 6) slots are ALREADY free before `clear_mask_i`!
        retire_cnt = max(0, len(fifo_slots) - (half - 2))
        cmask = 0
        for _ in range(min(retire_cnt, len(fifo_slots))):
            cmask |= 1 << fifo_slots.popleft()

        off0 = ((2 * cyc) * 8) & 0xFF8
        off1 = ((2 * cyc + 1) * 8) & 0xFF8

        obs = drv.step(
            n,
            mon,
            RawCamStimulus(
                clear_mask_i=cmask,
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x220,
                ld0_page_off_i=off0,
                ld0_size_i=8,
                ld0_pc_idx_i=0x140 | (cyc & 0x7F),
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x220,
                ld1_page_off_i=off1,
                ld1_size_i=8,
                ld1_pc_idx_i=0x240 | (cyc & 0x7F),
                st0_vld_i=1 if (cyc & 1) == 0 else 0,
                st0_pa_page_i=0x220,
                st0_page_off_i=(off0 + 64) & 0xFF8,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
            ),
            f"p2_{cyc}",
        )
        if obs["ld_fire_grant_o"] == 1:
            if obs["ld0_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld0_slot_oh_o"]))
            if obs["ld1_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld1_slot_oh_o"]))

    drv.step(n, mon, RawCamStimulus(), "p2_flush_a3")
    committed = mon.total_committed_loads - start_loads
    return {
        "cycles": measure_cycles,
        "committed_loads": committed,
        "loads_per_cycle": round(committed / measure_cycles, 4),
    }


def bench_03_unaligned_cross_64b_vector_stream(drv: RAWCAMDriver, n: int, measure_cycles: int = 160) -> dict:
    """Half-occupancy RAW table sustaining 2-wide unaligned cross-64B-cacheline SIMD/vector Loads."""
    all_mask = (1 << n) - 1
    half = n // 2
    mon = RawCamMonitor(n)
    drv.reset_one(n, mon)

    init_loads = [(0x330, ((i % 62) * 64) + 58, 12, 0x0A0 + i) for i in range(half)]
    fifo_slots: deque[int] = deque(drv.commit_loads(n, mon, init_loads, tag="p3_prefill"))
    assert len(fifo_slots) == half

    start_loads = mon.total_committed_loads
    for cyc in range(measure_cycles):
        retire_cnt = max(0, len(fifo_slots) - (half - 2))
        cmask = 0
        for _ in range(min(retire_cnt, len(fifo_slots))):
            cmask |= 1 << fifo_slots.popleft()

        line0 = (2 * cyc) % 62
        line1 = (2 * cyc + 1) % 62
        off0 = line0 * 64 + 58  # [58..69] crosses line0 -> line0+1
        off1 = line1 * 64 + 56  # [56..71] crosses line1 -> line1+1
        st_line = (cyc * 3) % 62

        obs = drv.step(
            n,
            mon,
            RawCamStimulus(
                clear_mask_i=cmask,
                ld0_req_vld_i=1,
                ld0_pa_page_i=0x330,
                ld0_page_off_i=off0,
                ld0_size_i=12,
                ld0_pc_idx_i=0x180 | (cyc & 0x7F),
                ld1_req_vld_i=1,
                ld1_pa_page_i=0x330,
                ld1_page_off_i=off1,
                ld1_size_i=16,
                ld1_pc_idx_i=0x280 | (cyc & 0x7F),
                st0_vld_i=1,
                st0_pa_page_i=0x330,
                st0_page_off_i=(st_line + 1) * 64 + 2,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=all_mask,
                st1_vld_i=1 if (cyc & 1) else 0,
                st1_pa_page_i=0x330,
                st1_page_off_i=st_line * 64 + 60,
                st1_size_i=8,
                st1_tlb_hit_i=1,
                st1_older_mask_i=all_mask,
            ),
            f"p3_{cyc}",
        )
        if obs["ld_fire_grant_o"] == 1:
            if obs["ld0_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld0_slot_oh_o"]))
            if obs["ld1_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld1_slot_oh_o"]))

    drv.step(n, mon, RawCamStimulus(), "p3_flush_a3")
    committed = mon.total_committed_loads - start_loads
    return {
        "cycles": measure_cycles,
        "committed_loads": committed,
        "loads_per_cycle": round(committed / measure_cycles, 4),
    }


def bench_04_mixed_ooo_disambig_workload(drv: RAWCAMDriver, n: int, measure_cycles: int = 240) -> dict:
    """240-cycle realistic OoO workload combining full-window sweeps, 38% cross-line Loads & dual Store probes."""
    rng = random.Random(900705 + n)
    all_mask = (1 << n) - 1
    mon = RawCamMonitor(n)
    drv.reset_one(n, mon)

    # Pre-generate deterministic instruction stream so every candidate faces identical demand
    load_stream: list[tuple[int, int, int, int]] = []
    for idx in range(measure_cycles * 3 + n + 8):
        pa = 0x440 + (idx % 2)
        if rng.random() < 0.38:
            # Cross-64B-cacheline Load
            ln = rng.randrange(63)
            sz = rng.choice((8, 12, 16))
            off = ln * 64 + (64 - rng.randint(1, sz - 1))
        else:
            sz = rng.choice((1, 2, 4, 8, 8, 16))
            ln = rng.randrange(64)
            off = ln * 64 + rng.randint(0, 64 - sz)
        pc = 0x040 + (idx % 0x380)
        load_stream.append((pa, off, sz, pc))

    fifo_slots: deque[int] = deque(drv.commit_loads(n, mon, load_stream[:n], tag="p4_prefill"))
    stream_ptr = n

    start_loads = mon.total_committed_loads
    for cyc in range(measure_cycles):
        # Alternate between full-window high-pressure phases (32 cycles) and medium-window phases (16 cycles)
        target_occ = n if ((cyc % 48) < 32) else (n - 3)
        want_free = 2
        curr_free = n - len(fifo_slots)
        if len(fifo_slots) >= target_occ:
            retire_cnt = max(0, want_free - curr_free)
        else:
            retire_cnt = 0
        cmask = 0
        for _ in range(min(retire_cnt, len(fifo_slots))):
            cmask |= 1 << fifo_slots.popleft()

        pa0, off0, sz0, pc0 = load_stream[stream_ptr]
        pa1, off1, sz1, pc1 = load_stream[stream_ptr + 1]
        issue1 = 0 if (cyc % 19 == 18) else 1

        st0_off = rng.randrange(4080)
        st1_sp2 = 1 if (cyc % 17 == 16) else 0
        st1_off = 0 if st1_sp2 else rng.randrange(4080)

        obs = drv.step(
            n,
            mon,
            RawCamStimulus(
                clear_mask_i=cmask,
                ld0_req_vld_i=1,
                ld0_pa_page_i=pa0,
                ld0_page_off_i=off0,
                ld0_size_i=sz0,
                ld0_pc_idx_i=pc0,
                ld1_req_vld_i=issue1,
                ld1_pa_page_i=pa1 if issue1 else 0,
                ld1_page_off_i=off1 if issue1 else 0,
                ld1_size_i=sz1 if issue1 else 1,
                ld1_pc_idx_i=pc1 if issue1 else 0,
                st0_vld_i=1,
                st0_pa_page_i=0x440 + (cyc & 1),
                st0_page_off_i=st0_off,
                st0_size_i=8,
                st0_tlb_hit_i=1,
                st0_older_mask_i=rng.randint(0, all_mask),
                st1_vld_i=1 if (cyc % 3 != 2) else 0,
                st1_pa_page_i=0x440,
                st1_page_off_i=st1_off,
                st1_size_i=6,
                st1_page_split2_i=st1_sp2,
                st1_tlb_hit_i=0 if (st1_sp2 and (cyc & 1)) else 1,
                st1_older_mask_i=rng.randint(0, all_mask),
            ),
            f"p4_{cyc}",
        )
        if obs["ld_fire_grant_o"] == 1:
            if obs["ld0_accept_o"] == 1 and obs["ld1_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld0_slot_oh_o"]))
                fifo_slots.append(onehot_to_idx(obs["ld1_slot_oh_o"]))
                stream_ptr += 2
            elif obs["ld0_accept_o"] == 1:
                fifo_slots.append(onehot_to_idx(obs["ld0_slot_oh_o"]))
                stream_ptr += 1

    drv.step(n, mon, RawCamStimulus(), "p4_flush_a3")
    committed = mon.total_committed_loads - start_loads
    return {
        "cycles": measure_cycles,
        "committed_loads": committed,
        "loads_per_cycle": round(committed / measure_cycles, 4),
    }


def run_all_perf(wave_path: Path) -> dict:
    drv = RAWCAMDriver(wave_path, cov=None)
    try:
        p1 = {f"c{n}": bench_01_full_window_sweep_reuse(drv, n) for n in ENTRY_COUNTS}
        p2 = {f"c{n}": bench_02_dual_aligned_superscalar_burst(drv, n) for n in ENTRY_COUNTS}
        p3 = {f"c{n}": bench_03_unaligned_cross_64b_vector_stream(drv, n) for n in ENTRY_COUNTS}
        p4 = {f"c{n}": bench_04_mixed_ooo_disambig_workload(drv, n) for n in ENTRY_COUNTS}
    finally:
        drv.close()

    sweep_tp = round(sum(p1[f"c{n}"]["loads_per_cycle"] for n in ENTRY_COUNTS) / len(ENTRY_COUNTS), 4)
    dual_tp = round(sum(p2[f"c{n}"]["loads_per_cycle"] for n in ENTRY_COUNTS) / len(ENTRY_COUNTS), 4)
    cross_tp = round(sum(p3[f"c{n}"]["loads_per_cycle"] for n in ENTRY_COUNTS) / len(ENTRY_COUNTS), 4)
    mixed_tp = round(sum(p4[f"c{n}"]["loads_per_cycle"] for n in ENTRY_COUNTS) / len(ENTRY_COUNTS), 4)

    return {
        "full_sweep_reuse_loads_per_cyc": sweep_tp,
        "dual_aligned_burst_loads_per_cyc": dual_tp,
        "cross_line_dual_loads_per_cyc": cross_tp,
        "mixed_ooo_disambig_loads_per_cyc": mixed_tp,
        "by_scale": {
            "perf_01_full_window_sweep_reuse": p1,
            "perf_02_dual_aligned_superscalar_burst": p2,
            "perf_03_unaligned_cross_64b_vector_stream": p3,
            "perf_04_mixed_ooo_disambig_workload": p4,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wave", type=Path, default=Path("/tmp/raw_cam_perf.fst"))
    args = parser.parse_args()
    rep = run_all_perf(args.wave)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
