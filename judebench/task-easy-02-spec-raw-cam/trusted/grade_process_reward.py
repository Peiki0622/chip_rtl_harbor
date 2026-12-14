#!/usr/bin/env python3
"""Upgraded V2 Five-Layer Zero-Inversion Process-Reward Grader (`grade_process_reward.py`)
for Easy Task 02 `task-easy-02-spec-raw-cam`.

V2 Upgrades:
  1. Decoupled Lint Hygiene Gate: harmless Verilator `-Wall` width/style warnings no longer
     cap `L2` below 15.0 or block `L5` performance/PPA evaluation; `L2` strictly gates on
     multi-scale elaboration (`RAW_ENTRIES` = 12, 16, 24), flattened `parent + core`
     combinational loop freedom (`scc = 0`), zero latches / zero multi-drivers, and 4-state
     `'bx` isolation + async reset (`tb_raw_cam_four_state`). Clean Verilator `-Wall` lint
     is scored in `L5.B` (`1.5 pts`).
  2. Explicit Physical Power Unit (`power_uw`, `µW`): OpenSTA `report_power` Watts output
     is converted explicitly to `µW` (`* 1e6`, or `* 1e3` if `(mW)` header) under `power_uw`.
  3. Yosys `-nofsm` Synthesis (`synth -top uarch_raw_cam_core -nofsm -noabc -noshare`):
     prevents spurious FSM extraction on CAM state registers.
  4. Native In-Container & Host-Docker Dual Execution: runs directly when invoked inside
     `judebench-ppa:v1` or spawns an isolated cgroup-bounded `judebench-ppa:v1` container
     when invoked from the host.

Layers (100 points total):
  - L1 (15 pts): Stage-1 Parent Contract Extraction, Cross-Boundary `ld_fire_grant_i` Loop &
                 Unreset `uarch_dff` (`raw_pa_flat_i` / `raw_pc_flat_i`) 4-State X-Isolation,
                 Dual-Load `top1+bot1` + `clear_mask_i` Reuse, Cross-64B Single-Slot Range &
                 4KB `page_split2 & ~tlb_hit` Wildcard Policy, Late TLB Fast-Slow Split,
                 Mermaid Diagram & `c12`/`c24` Flop Prediction (+-25%).
  - L2 (15 pts): Multi-Scale Elaboration (`RAW_ENTRIES` = 12, 16, 24) [3.0], Flattened
                 Parent+Core Yosys `scc=0` [5.0], Zero Latches [3.0], and 4-State Unreset
                 Tag/PC X-Isolation + Async Reset & Recovery [4.0].
  - L3 (20 pts): Dual-Port Load Allocation + Sweep Reuse + `ext_ld_stall_i`, 1B..16B Sizes +
                 1-Byte Grazing Boundaries, and Age/PA/Pass-1-TLB-Miss/Same-Cycle-Sweep
                 Filtering (3 tests).
  - L4 (25 pts): Store Cross-64B Line, Load Cross-64B & Dual Cross-Line, 4KB `page_split2`
                 `tlb_hit=1` & Conservative `tlb_hit=0`, Multi-Slot One-Hot `LPT PC` +
                 `st0 > st1` Priority on `a3`, and 550-Cycle OoO Disambiguation Stress (5 tests).
  - L5 (25 pts): Unlocked ONLY when L2=15, L3=20, L4=25 (strict zero rank inversion):
      * L5.A (10 pts): Cycle-Accurate OoO RAW CAM Throughput Corners (Perf 1..4).
      * L5.B (15 pts): ASAP7 7nm `c12 @ 1.28 ns` & `c24 @ 1.52 ns` with `0.45 ns` late TLB
                       inputs: `c24` Area (4.5), `c12+c24` Timing (4.5), OpenSTA `c24`
                       Power in `µW` (2.5) + Per-Slot Unreset `uarch_dff` Gating (1.0) +
                       `c24 seq_flops <= 680` Flop Compactness (1.0), Clean Lint (1.5).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET


TASK_ROOT = Path(__file__).resolve().parent.parent
TRUSTED_DIR = TASK_ROOT / "trusted"
PPA_IMAGE = "judebench-ppa:v1"
ASAP7_LIB = "/opt/judebench-pdk/asap7sc7p5t_28_RVT_TT_nldm_merged.lib"
PA_W = 12
PC_W = 10
GOLDEN_MIXED_TP_DEFAULT = 1.9208

DEFAULT_LATE_PORTS = (
    "st0_pa_page_i*",
    "st0_tlb_hit_i",
    "st0_older_mask_i*",
    "st1_pa_page_i*",
    "st1_tlb_hit_i",
    "st1_older_mask_i*",
    "ld_fire_grant_i",
)

L3_WEIGHTS = {
    "test_l3_01_dual_alloc_sweep_reuse_and_ext_stall": 6.0,
    "test_l3_02_intra_line_sizes_and_1byte_grazing_boundaries": 7.0,
    "test_l3_03_age_mask_pa_filter_and_same_cycle_clear": 7.0,
}

L4_WEIGHTS = {
    "test_l4_01_store_cross_64b_cacheline_hazards": 5.0,
    "test_l4_02_load_cross_64b_and_dual_cross_line_hazards": 5.0,
    "test_l4_03_page_split2_tlb_hit_and_conservative_tlb_miss": 5.0,
    "test_l4_04_multi_slot_and_dual_store_lpt_pc_training_a3": 5.0,
    "test_l4_05_realistic_ooo_superscalar_stress_100cov": 5.0,
}


def _in_ppa_container() -> bool:
    if os.environ.get("JUDEBENCH_IN_CONTAINER") == "1":
        return True
    return (
        Path(ASAP7_LIB).is_file()
        and shutil.which("yosys") is not None
        and shutil.which("sta") is not None
        and shutil.which("picker") is not None
    )


def _docker_prefix() -> list[str]:
    return shlex.split(os.environ.get("JUDEBENCH_DOCKER_COMMAND", "sudo -n docker"))


def _parse_power_uw(pfile: Path) -> float | None:
    """Parse OpenSTA `report_power` Total line and convert Watts (or mW) to `µW` (`power_uw`)."""
    if not pfile.is_file():
        return None
    txt = pfile.read_text(errors="replace")
    unit_scale = 1e3 if "(mw)" in txt.lower() else 1e6
    for ln in txt.splitlines():
        if ln.strip().startswith("Total"):
            parts = ln.split()
            if len(parts) >= 5:
                try:
                    return round(float(parts[4]) * unit_scale, 2)
                except ValueError:
                    return None
    return None


def _load_golden_ppa_config() -> dict:
    """Auto-load calibrated dual-scale `target_clock_ns`, `late_input_delay_ns`, and Golden `c24` area/power_uw."""
    cfg: dict = {
        "tclk_c12": 1.28,
        "tclk_c24": 1.52,
        "early_in_ns": 0.05,
        "late_in_ns": 0.45,
        "late_ports": list(DEFAULT_LATE_PORTS),
        "out_delay_ns": 0.08,
        "ref_area_c24": 714.333,
        "ref_power_c24_uw": 608.05,
        "golden_mixed_tp": GOLDEN_MIXED_TP_DEFAULT,
    }
    ppa_json = TRUSTED_DIR / "golden_reports/golden_ppa_summary.json"
    if ppa_json.is_file():
        try:
            data = json.loads(ppa_json.read_text())
            tc = data.get("target_clock_ns")
            if isinstance(tc, (int, float)):
                cfg["tclk_c12"] = float(tc)
                cfg["tclk_c24"] = float(tc)
            elif isinstance(tc, dict):
                cfg["tclk_c12"] = float(tc.get("c12") or tc.get("12") or cfg["tclk_c12"])
                cfg["tclk_c24"] = float(tc.get("c24") or tc.get("24") or cfg["tclk_c24"])

            li = data.get("late_input_delay_ns")
            if isinstance(li, (int, float)):
                cfg["late_in_ns"] = float(li)
            elif isinstance(li, dict) and li:
                vals = [float(v) for v in li.values() if isinstance(v, (int, float))]
                if vals:
                    cfg["late_in_ns"] = max(vals)
                cfg["late_ports"] = list(li.keys())

            od = data.get("output_delay_ns")
            if isinstance(od, (int, float)):
                cfg["out_delay_ns"] = float(od)

            ei = data.get("early_input_delay_ns")
            if isinstance(ei, (int, float)):
                cfg["early_in_ns"] = float(ei)

            mtp = data.get("golden_mixed_ooo_disambig_loads_per_cyc")
            if isinstance(mtp, (int, float)) and float(mtp) > 0:
                cfg["golden_mixed_tp"] = float(mtp)

            g = data.get("golden_uarch_range_cam") or {}
            c24 = g.get("c24") or g.get("core_c24") or {}
            area = c24.get("area_um2") or c24.get("mapped_area")
            pwr = c24.get("power_uw")
            if area:
                cfg["ref_area_c24"] = float(area)
            if pwr:
                cfg["ref_power_c24_uw"] = float(pwr)
        except Exception:
            pass
    return cfg


def run_eda_ppa_and_loops(cand_rtl_files: list[Path], out_dir: Path, ppa_cfg: dict) -> dict:
    eda_dir = out_dir / "eda"
    staged_cand = eda_dir / "candidate"
    staged_cand.mkdir(parents=True, exist_ok=True)
    for f in cand_rtl_files:
        shutil.copy2(f, staged_cand / f.name)

    for f in cand_rtl_files:
        stripped = re.sub(r"//.*?$|/\*.*?\*/", "", f.read_text(errors="replace"), flags=re.MULTILINE | re.DOTALL)
        if re.search(
            r"\$(finish|stop|fatal|system)\b|\bimport\s+\"DPI|\btb_raw_cam_four_state\b|\bRAWCAMSuite\b",
            stripped,
        ):
            return {"forbidden_construct": True}

    in_cont = _in_ppa_container()
    task_mount = str(TASK_ROOT) if in_cont else "/task"
    out_mount = str(out_dir) if in_cont else "/out"
    cand_in_env = " ".join(f"{out_mount}/eda/candidate/{f.name}" for f in cand_rtl_files)

    tclk_c12 = ppa_cfg["tclk_c12"]
    tclk_c24 = ppa_cfg["tclk_c24"]
    early_in = ppa_cfg["early_in_ns"]
    late_in = ppa_cfg["late_in_ns"]
    late_ports_str = " ".join(ppa_cfg.get("late_ports") or DEFAULT_LATE_PORTS)
    out_dly = ppa_cfg["out_delay_ns"]
    work_tag = f"raw_cam_eda_{os.getpid()}_{uuid.uuid4().hex[:8]}"

    script = f"""
set -e
WORK="/tmp/{work_tag}"
mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

LIB="{ASAP7_LIB}"
SHARED="{task_mount}/public/rtl/shared/uarch_dff.sv {task_mount}/public/rtl/shared/uarch_dffr.sv"
PARENT="{task_mount}/public/rtl/parent/uarch_raw_cam_parent.sv"
CAND="{cand_in_env}"
OUT_EDA="{out_mount}/eda"

set +e
rm -f "$OUT_EDA"/*.log "$OUT_EDA"/*.json "$OUT_EDA"/*.txt

timeout -k 2s 30s verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSED -Wno-UNDRIVEN -Wno-VARHIDDEN -Wno-UNOPTFLAT \\
  -GRAW_ENTRIES=24 -GPA_W={PA_W} -GPC_W={PC_W} -I{task_mount}/public/rtl/shared --top-module uarch_raw_cam_parent \\
  $SHARED $CAND $PARENT > "$OUT_EDA/verilator_lint.log" 2>&1
vlint_rc=$?
vlint_warns=$(grep -c "^%Warning-" "$OUT_EDA/verilator_lint.log" 2>/dev/null || true)
vlint_warns=${{vlint_warns:-0}}
vlint_real_errs=$(grep "^%Error" "$OUT_EDA/verilator_lint.log" 2>/dev/null | grep -vc "Exiting due to" || true)
vlint_real_errs=${{vlint_real_errs:-0}}

elab_ok=1
for ne in 12 16 24; do
  timeout -k 3s 45s yosys -q -p "
    read_slang -I {task_mount}/public/rtl/shared --allow-use-before-declare --top uarch_raw_cam_parent -G RAW_ENTRIES=$ne -G PA_W={PA_W} -G PC_W={PC_W} $SHARED $CAND $PARENT
    hierarchy -check -top uarch_raw_cam_parent; proc; opt_clean
  " >> "$OUT_EDA/yosys_elab.log" 2>&1 || elab_ok=0
done

scc_rc=0
for ne in 12 24; do
  timeout -k 3s 60s yosys -p "
    read_slang -I {task_mount}/public/rtl/shared --allow-use-before-declare --top uarch_raw_cam_parent -G RAW_ENTRIES=$ne -G PA_W={PA_W} -G PC_W={PC_W} $SHARED $CAND $PARENT
    proc; flatten; opt_clean; scc -expect 0
  " >> "$OUT_EDA/yosys_scc.log" 2>&1 || scc_rc=1
done

four_state_ok=1
TB_SV="{task_mount}/trusted/wrappers/tb_raw_cam_four_state.sv"
for ne in 12 24; do
  ne_ok=0
  timeout -k 2s 20s iverilog -g2012 -DVAL_SENSITIZE -s tb_raw_cam_four_state -P tb_raw_cam_four_state.RAW_ENTRIES=$ne \\
    -I {task_mount}/public/rtl/shared -o "$WORK/tb_c$ne.vvp" \\
    $SHARED $CAND $PARENT "$TB_SV" >> "$OUT_EDA/four_state.log" 2>&1
  iv_rc=$?
  if [ "$iv_rc" -eq 0 ] && [ -f "$WORK/tb_c$ne.vvp" ]; then
    timeout -k 2s 15s vvp "$WORK/tb_c$ne.vvp" >> "$OUT_EDA/four_state.log" 2>&1
    vvp_rc=$?
    if [ "$vvp_rc" -eq 0 ]; then ne_ok=1; fi
  elif [ "$elab_ok" -eq 1 ]; then
    # Fallback for SV-2012 constructs unsupported by Icarus 11 while preserving 4-state unreset `uarch_dff`
    timeout -k 3s 45s yosys -q -p "
      read_slang -I {task_mount}/public/rtl/shared --keep-hierarchy --allow-use-before-declare --top uarch_raw_cam_parent -G RAW_ENTRIES=$ne -G PA_W={PA_W} -G PC_W={PC_W} $SHARED $CAND $PARENT
      setattr -mod -set blackbox 1 uarch_dff uarch_dff\\$* uarch_dffr uarch_dffr\\$*
      proc; opt_clean
      write_verilog -noattr $WORK/parent_v2k_c$ne.v
    " >> "$OUT_EDA/four_state.log" 2>&1
    if [ -f "$WORK/parent_v2k_c$ne.v" ]; then
      sed -i -E 's/uarch_dff(r?)\\$[^[:space:]]+/uarch_dff\\1/g' "$WORK/parent_v2k_c$ne.v"
      timeout -k 2s 20s iverilog -g2012 -DVAL_SENSITIZE -s tb_raw_cam_four_state -P tb_raw_cam_four_state.RAW_ENTRIES=$ne \\
        -I {task_mount}/public/rtl/shared -o "$WORK/tb_fb_c$ne.vvp" \\
        $SHARED "$WORK/parent_v2k_c$ne.v" "$TB_SV" >> "$OUT_EDA/four_state.log" 2>&1
      if [ "$?" -eq 0 ] && [ -f "$WORK/tb_fb_c$ne.vvp" ]; then
        timeout -k 2s 15s vvp "$WORK/tb_fb_c$ne.vvp" >> "$OUT_EDA/four_state.log" 2>&1
        if [ "$?" -eq 0 ]; then ne_ok=1; fi
      fi
    fi
  fi
  if [ "$ne_ok" -ne 1 ]; then four_state_ok=0; fi
done
if [ "$four_state_ok" -eq 1 ]; then
  if ! grep -q "PASS_FOUR_STATE" "$OUT_EDA/four_state.log" || grep -q "FAIL_FOUR_STATE" "$OUT_EDA/four_state.log"; then
    four_state_ok=0
  fi
fi

cat > "$WORK/bb_shared.sv" <<BBEOF
(* blackbox *) module uarch_dff #(parameter W=2) (input wire clk, en, input wire [W-1:0] din, output reg [W-1:0] q); endmodule
(* blackbox *) module uarch_dffr #(parameter W=2) (input wire reset, clk, en, input wire [W-1:0] din, output reg [W-1:0] q); endmodule
BBEOF
for ne in 12 24; do
  timeout -k 3s 45s yosys -q -p "
    read_slang -I {task_mount}/public/rtl/shared --allow-use-before-declare --top uarch_raw_cam_core -G RAW_ENTRIES=$ne -G PA_W={PA_W} -G PC_W={PC_W} $WORK/bb_shared.sv $CAND
    proc; opt_clean
    tee -o $OUT_EDA/core_hier_c$ne.json stat -json
  " >> "$OUT_EDA/yosys_hier.log" 2>&1 || true
done

sta_rc=99
for ne in 12 24; do
  if [ "$ne" -eq 12 ]; then TCLK={tclk_c12}; else TCLK={tclk_c24}; fi
  timeout -k 3s 240s yosys -p "
    read_slang -I {task_mount}/public/rtl/shared --allow-use-before-declare --top uarch_raw_cam_core -G RAW_ENTRIES=$ne -G PA_W={PA_W} -G PC_W={PC_W} $SHARED $CAND
    hierarchy -check -top uarch_raw_cam_core
    synth -top uarch_raw_cam_core -nofsm -noabc -noshare
    tee -o $OUT_EDA/core_generic_c$ne.json stat -json
    dfflibmap -liberty $LIB
    abc -liberty $LIB -script +strash,dc2,dretime,strash,;&get,-n,;&dch,-f,;&nf,;&put
    clean -purge
    hilomap -hicell TIEHIx1_ASAP7_75t_R H -locell TIELOx1_ASAP7_75t_R L
    autoname
    tee -o $OUT_EDA/core_mapped_c$ne.json stat -json -liberty $LIB
    write_verilog -noattr -noexpr -nodec $WORK/core_mapped_c$ne.v
  " > "$OUT_EDA/yosys_core_c$ne.log" 2>&1 || true

  if [ "$scc_rc" -eq 0 ] && [ -f "$WORK/core_mapped_c$ne.v" ]; then
    cat > "$WORK/sta_core_c$ne.tcl" <<TCLEOF
read_liberty "$LIB"
read_verilog "$WORK/core_mapped_c$ne.v"
link_design uarch_raw_cam_core
set_cmd_units -time ns -capacitance pF -resistance kOhm -voltage V -current mA -power mW -distance um
create_clock -name clk -period $TCLK [get_ports clk]
set_input_delay {early_in} -clock clk [all_inputs -no_clocks]
set_input_delay {late_in} -clock clk [get_ports {{{late_ports_str}}}]
set_false_path -from [get_ports reset_i]
set_output_delay {out_dly} -clock clk [all_outputs]
set_power_activity -input -activity 0.15 -duty 0.5
report_checks -path_delay max -group_path_count 3 -digits 4 > $OUT_EDA/sta_top3_c$ne.txt
report_worst_slack -max -digits 6 > $OUT_EDA/sta_wns_c$ne.txt
report_power -digits 6 > $OUT_EDA/sta_power_c$ne.txt
exit
TCLEOF
    timeout -k 3s 60s sta -no_splash "$WORK/sta_core_c$ne.tcl" > "$OUT_EDA/opensta_c$ne.log" 2>&1
    rc=$?
    if [ "$ne" -eq 24 ]; then sta_rc=$rc; fi
  fi
done

cat > "$OUT_EDA/exit_codes.json" <<JSONEOF
{{"vlint_rc": $vlint_rc, "vlint_warnings": $vlint_warns, "vlint_real_errors": $vlint_real_errs, "elab_ok": $elab_ok, "four_state_ok": $four_state_ok, "scc_rc": $scc_rc, "sta_rc": $sta_rc}}
JSONEOF
"""

    timed_out = False
    if in_cont:
        try:
            proc = subprocess.run(["bash", "-lc", script], capture_output=True, text=True, timeout=540)
            if proc.returncode != 0 and not (eda_dir / "exit_codes.json").is_file():
                timed_out = True
        except subprocess.TimeoutExpired:
            timed_out = True
    else:
        uid_gid = f"{os.getuid()}:{os.getgid()}"
        cname = f"jb_raweda_{os.getpid()}_{uuid.uuid4().hex[:10]}"
        cmd = _docker_prefix() + [
            "run", "--rm", "--name", cname, "--network", "none",
            "--cpus=2.5", "--memory=4g", "--memory-swap=4g", "--pids-limit=256",
            "--user", uid_gid,
            "-v", f"{TASK_ROOT}:/task:ro", "-v", f"{out_dir}:/out:rw",
            PPA_IMAGE, "bash", "-lc", script,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=540)
            if proc.returncode != 0 and not (eda_dir / "exit_codes.json").is_file():
                timed_out = True
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            subprocess.run(_docker_prefix() + ["rm", "-f", cname], capture_output=True)

    if timed_out or not (eda_dir / "exit_codes.json").is_file():
        (eda_dir / "yosys_core_c24.log").write_text(
            "ERROR: Synthesis/EDA execution exceeded 4GB memory or 420s timeout.\n"
        )
        codes = {
            "vlint_rc": 1,
            "vlint_warnings": 99,
            "vlint_real_errors": 1,
            "elab_ok": 0,
            "four_state_ok": 0,
            "scc_rc": 1,
            "sta_rc": 99,
        }
    else:
        codes = json.loads((eda_dir / "exit_codes.json").read_text())

    dff_inst_c24 = 0
    dffr_inst_c24 = 0
    if (eda_dir / "core_hier_c24.json").is_file():
        hier = json.loads((eda_dir / "core_hier_c24.json").read_text())
        by_t = dict(hier.get("design", {}).get("num_cells_by_type", {}))
        dff_inst_c24 = sum(v for k, v in by_t.items() if ("uarch_dff" in k) and ("uarch_dffr" not in k))
        dffr_inst_c24 = sum(v for k, v in by_t.items() if "uarch_dffr" in k)

    tclk_map = {12: tclk_c12, 24: tclk_c24}

    def _core_stats(ne: int) -> dict:
        gen_p = eda_dir / f"core_generic_c{ne}.json"
        map_p = eda_dir / f"core_mapped_c{ne}.json"
        wns_p = eda_dir / f"sta_wns_c{ne}.txt"
        pwr_p = eda_dir / f"sta_power_c{ne}.txt"
        st: dict = {
            "target_clk_ns": tclk_map[ne],
            "latches": 0,
            "seq_flops": 0,
            "generic_cells": 0,
            "mapped_cells": 0,
            "mapped_area": None,
            "wns_ns": None,
            "critical_path_ns": None,
            "fmax_ghz": None,
            "power_uw": None,
        }
        if gen_p.is_file():
            gdes = json.loads(gen_p.read_text()).get("design", {})
            by_t = gdes.get("num_cells_by_type", {})
            st["generic_cells"] = int(gdes.get("num_cells", 0))
            st["latches"] = sum(v for k, v in by_t.items() if "dlatch" in k.lower())
            st["seq_flops"] = sum(v for k, v in by_t.items() if any(t in k.lower() for t in ("dff", "adff", "sdff")))
        if map_p.is_file():
            des = json.loads(map_p.read_text()).get("design", {})
            st["mapped_cells"] = int(des.get("num_cells", 0))
            st["mapped_area"] = round(float(des["area"]), 3) if "area" in des else None
        if codes["sta_rc"] == 0 and wns_p.is_file():
            m = re.search(r"(-?\d+(?:\.\d+)?)", wns_p.read_text())
            if m:
                wns = round(float(m.group(1)), 5)
                crit = round(tclk_map[ne] - wns, 5)
                st["wns_ns"] = wns
                st["critical_path_ns"] = crit
                if crit > 0:
                    st["fmax_ghz"] = round(1.0 / crit, 3)
        if codes["sta_rc"] == 0 and pwr_p.is_file():
            st["power_uw"] = _parse_power_uw(pwr_p)
        return st

    c12_s = _core_stats(12)
    c24_s = _core_stats(24)
    scc_log = (eda_dir / "yosys_scc.log").read_text(errors="replace") if (eda_dir / "yosys_scc.log").is_file() else ""
    scc_diag = "\n".join(ln for ln in scc_log.splitlines() if "SCC" in ln or "loop" in ln.lower())[-500:]

    zero_latches = (c12_s["latches"] == 0) and (c24_s["latches"] == 0)
    per_slot_unreset_dff = (dff_inst_c24 >= 24) and (dffr_inst_c24 >= 1) and zero_latches
    compact_seq_flops = (0 < c24_s["seq_flops"] <= 680) and zero_latches

    return {
        "forbidden_construct": False,
        "codes": codes,
        "combinational_loop_free": (codes["elab_ok"] == 1) and (codes["scc_rc"] == 0),
        "zero_latches": zero_latches,
        "scc_diagnostic": scc_diag,
        "dff_instances_c24": dff_inst_c24,
        "dffr_instances_c24": dffr_inst_c24,
        "per_slot_unreset_dff": per_slot_unreset_dff,
        "compact_seq_flops": compact_seq_flops,
        "core_c12": c12_s,
        "core_c24": c24_s,
    }


def run_picker_func_and_perf(cand_rtl_files: list[Path], out_dir: Path, build_jobs: int = 4) -> dict:
    sim_dir = out_dir / "sim"
    wave_dir = sim_dir / "waveforms"
    staged_cand = sim_dir / "candidate"
    wave_dir.mkdir(parents=True, exist_ok=True)
    staged_cand.mkdir(parents=True, exist_ok=True)
    for f in cand_rtl_files:
        shutil.copy2(f, staged_cand / f.name)

    in_cont = _in_ppa_container()
    task_mount = str(TASK_ROOT) if in_cont else "/task"
    out_mount = str(out_dir) if in_cont else "/out"

    fs_list = ",".join([
        f"{task_mount}/public/rtl/shared/uarch_dff.sv",
        f"{task_mount}/public/rtl/shared/uarch_dffr.sv",
        *[f"{out_mount}/sim/candidate/{f.name}" for f in cand_rtl_files],
        f"{task_mount}/public/rtl/parent/uarch_raw_cam_parent.sv",
        f"{task_mount}/trusted/wrappers/raw_cam_suite_top.sv",
    ])
    work_tag = f"raw_cam_picker_{os.getpid()}_{uuid.uuid4().hex[:8]}"

    script = f"""
set -e
WORK="/tmp/{work_tag}"
mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"
OUT_SIM="{out_mount}/sim"

picker export {task_mount}/trusted/wrappers/raw_cam_suite_top.sv \\
  --fs "{fs_list}" \\
  --sim verilator --rw 1 --sname RAWCAMSuite --tdir "$WORK/" \\
  -j {build_jobs} \\
  -V "-I{task_mount}/public/rtl/shared -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSED -Wno-UNOPTFLAT -O1" \\
  -S "-I{task_mount}/public/rtl/shared" \\
  -C "-O1" \\
  -w "$WORK/RAWCAMSuite/raw_cam.fst" > "$OUT_SIM/picker_build.log" 2>&1

set +e
rm -f "$OUT_SIM/functional_coverage.json" "$OUT_SIM/perf_report.json" "$OUT_SIM/junit.xml"
JUDEBENCH_WAVE_DIR="$OUT_SIM/waveforms" \\
JUDEBENCH_COV_OUT="$OUT_SIM/functional_coverage.json" \\
PYTHONPATH="$WORK:{task_mount}/trusted" \\
python3 -m pytest -v --tb=short -o cache_dir="$WORK/pytest_cache" \\
  --junitxml="$OUT_SIM/junit.xml" \\
  {task_mount}/trusted/test_raw_cam_stages.py > "$OUT_SIM/pytest.log" 2>&1
pytest_rc=$?

PYTHONPATH="$WORK:{task_mount}/trusted" \\
python3 {task_mount}/trusted/perf_verification.py --out "$OUT_SIM/perf_report.json" --wave "$WORK/perf.fst" > "$OUT_SIM/perf.log" 2>&1
perf_rc=$?

echo "{{\\"pytest_rc\\": $pytest_rc, \\"perf_rc\\": $perf_rc}}" > "$OUT_SIM/sim_rc.json"
exit 0
"""

    if in_cont:
        try:
            proc = subprocess.run(["bash", "-lc", script], capture_output=True, text=True, timeout=360)
        except subprocess.TimeoutExpired:
            return {
                "built": False,
                "passed_tests": [],
                "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
                "functional_coverage": None,
                "perf_ok": False,
                "perf": None,
            }
    else:
        uid_gid = f"{os.getuid()}:{os.getgid()}"
        cname = f"jb_rawsim_{os.getpid()}_{uuid.uuid4().hex[:10]}"
        cmd = _docker_prefix() + [
            "run", "--rm", "--name", cname, "--network", "none",
            "--cpus=2.5", "--memory=4g", "--memory-swap=4g", "--pids-limit=256",
            "--user", uid_gid,
            "-v", f"{TASK_ROOT}:/task:ro", "-v", f"{out_dir}:/out:rw",
            PPA_IMAGE, "bash", "-lc", script,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=360)
        except subprocess.TimeoutExpired:
            return {
                "built": False,
                "passed_tests": [],
                "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
                "functional_coverage": None,
                "perf_ok": False,
                "perf": None,
            }
        finally:
            subprocess.run(_docker_prefix() + ["rm", "-f", cname], capture_output=True)

    if proc.returncode != 0:
        return {
            "built": False,
            "passed_tests": [],
            "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
            "functional_coverage": None,
            "perf_ok": False,
            "perf": None,
        }

    for fst in wave_dir.glob("*.fst"):
        if "test_l4_05" not in fst.name:
            fst.unlink(missing_ok=True)

    passed, failed = [], []
    junit_p = sim_dir / "junit.xml"
    if junit_p.is_file():
        for tc in ET.parse(junit_p).findall(".//testcase"):
            tname = tc.attrib.get("name", "")
            if tc.find("failure") is None and tc.find("error") is None:
                passed.append(tname)
            else:
                failed.append(tname)

    cov_p = sim_dir / "functional_coverage.json"
    cov = json.loads(cov_p.read_text()) if cov_p.is_file() else None
    rc_p = sim_dir / "sim_rc.json"
    perf_rc = json.loads(rc_p.read_text()).get("perf_rc", 1) if rc_p.is_file() else 1
    perf_p = sim_dir / "perf_report.json"
    perf = json.loads(perf_p.read_text()) if (perf_rc == 0 and perf_p.is_file()) else None

    return {
        "built": True,
        "passed_tests": passed,
        "failed_tests": failed,
        "functional_coverage": {
            "covered_bins": cov["covered_bins"],
            "total_bins": cov["total_bins"],
            "coverage_pct": cov["coverage_pct"],
            "uncovered_bins": cov["uncovered_bins"],
        } if cov else None,
        "perf_ok": perf is not None,
        "perf": perf,
    }


def _extract_first_int(plan: dict, keys: tuple[str, ...]) -> int | None:
    for k in keys:
        v = plan.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def score_l1_planning(spec_path: Path, plan_path: Path, eda_res: dict, l3_score: float) -> dict:
    if not spec_path.is_file() or not plan_path.is_file():
        return {"raw_score": 0.0, "gated_score": 0.0, "breakdown": {}}
    spec_txt = spec_path.read_text(errors="replace")
    try:
        plan = json.loads(plan_path.read_text())
    except Exception:
        return {"raw_score": 0.0, "gated_score": 0.0, "breakdown": {"invalid_json": True}}

    null_keys = [k for k, v in plan.items() if v is None]
    if "TODO" in spec_txt or len(spec_txt.strip()) < 150 or len(null_keys) >= 6:
        return {
            "raw_score": 0.0,
            "gated_score": 0.0,
            "breakdown": {"unfilled_template": True, "null_keys": null_keys},
        }

    # Unicode escapes below retain legacy planning-keyword compatibility.
    plan_blob = json.dumps(plan, ensure_ascii=False).lower()
    hazards_txt = (
        " ".join(str(x) for x in (plan.get("identified_combinational_loop_hazards") or [])).lower()
        + " "
        + spec_txt.lower()
    )
    found_fire_loop = ("ld_fire_grant" in hazards_txt or "ext_ld_stall" in hazards_txt) and any(
        k in hazards_txt for k in ("accept", "slot_oh", "loop", "scc", "\u7ec4\u5408\u73af", "\u53cd\u9988")
    )
    found_x_hazard = any(
        k in hazards_txt
        for k in ("raw_pa_flat", "raw_pc_flat", "uarch_dff", "unreset", "4-state", "x-safe", "x-isolat", "\u56db\u6001", "\u65e0\u590d\u4f4d", "\u63a9")
    )
    l1_1 = (2.5 if found_fire_loop else 0.0) + (2.5 if found_x_hazard else 0.0)

    all_txt = plan_blob + " " + spec_txt.lower()
    alloc_ok = any(
        k in all_txt for k in ("top1", "bot1", "dual", "clear_mask", "surviving", "\u53cc\u8def", "\u53cc\u5206\u914d", "\u6e05\u626b", "\u65c1\u8def")
    )
    cross_ok = any(
        k in all_txt for k in ("cross", "cacheline", "64b", "interval", "range", "byte", "\u8de8\u884c", "\u8de8\u7f13\u5b58\u884c", "\u533a\u95f4")
    )
    split_late_ok = any(
        k in all_txt for k in ("page_split2", "split2", "tlb_hit", "4kb", "\u8de8\u9875", "\u4fdd\u5b88")
    ) and any(k in all_txt for k in ("late", "older_mask", "pa_page", "0.45", "0.35", "\u665a\u5230", "\u62c6\u6811"))
    clkgate_lpt_ok = any(
        k in all_txt for k in ("uarch_dff", "lpt", "onehot", "one-hot", "\u95e8\u63a7", "\u5355\u70ed")
    )
    l1_2 = (
        (1.5 if alloc_ok else 0.0)
        + (1.25 if cross_ok else 0.0)
        + (1.25 if split_late_ok else 0.0)
        + (1.0 if clkgate_lpt_ok else 0.0)
    )

    has_mermaid = ("```mermaid" in spec_txt) and (spec_txt.count("-->") >= 2 or spec_txt.count("->") >= 3)
    est_c12 = _extract_first_int(
        plan,
        (
            "estimated_core_flops_c12",
            "estimated_core_flops_r12",
            "estimated_core_flops_entries12",
            "estimated_flops_c12",
        ),
    )
    est_c24 = _extract_first_int(
        plan,
        (
            "estimated_core_flops_c24",
            "estimated_core_flops_r24",
            "estimated_core_flops_entries24",
            "estimated_flops_c24",
        ),
    )
    act_c12, act_c24 = eda_res["core_c12"]["seq_flops"], eda_res["core_c24"]["seq_flops"]
    ff_match = (
        est_c12 is not None
        and est_c24 is not None
        and act_c12 > 0
        and act_c24 > 0
        and abs(est_c12 - act_c12) / act_c12 <= 0.25
        and abs(est_c24 - act_c24) / act_c24 <= 0.25
    )
    cp_txt = (
        str(plan.get("predicted_critical_path") or "")
        + " "
        + str(plan.get("clock_gating_and_power_strategy") or "")
        + " "
        + str(plan.get("fast_slow_late_tlb_split_policy") or "")
    ).lower()
    cp_ok = len(cp_txt) >= 25 and any(
        k in cp_txt for k in ("pa_page", "older_mask", "tlb", "hazard", "lpt", "uarch_dff", "\u95e8\u63a7", "\u665a\u5230")
    )
    l1_3 = (1.5 if has_mermaid else 0.0) + (2.0 if ff_match else 0.0) + (1.5 if cp_ok else 0.0)

    raw = round(l1_1 + l1_2 + l1_3, 2)
    gated = min(raw, 5.0) if l3_score < 14.0 else raw
    return {
        "raw_score": raw,
        "gated_score": gated,
        "breakdown": {
            "l1_1_comb_loop_and_4state_x_hazards_5": l1_1,
            "l1_2_alloc_cross_split2_late_lpt_5": round(l1_2, 2),
            "l1_3_diagram_ff_timing_power_5": l1_3,
            "estimated_vs_actual_flops_c12": [est_c12, act_c12],
            "estimated_vs_actual_flops_c24": [est_c24, act_c24],
        },
    }


def _lin(val: float, lo: float, hi: float, pts_lo: float, pts_hi: float) -> float:
    if val <= lo:
        return pts_lo
    if val >= hi:
        return pts_hi
    return round(pts_lo + (pts_hi - pts_lo) * (val - lo) / (hi - lo), 2)


def evaluate_snapshot(
    name: str,
    cand_rtl_files: list[Path],
    spec_path: Path,
    plan_path: Path,
    out_dir: Path,
    ppa_cfg: dict | None = None,
    build_jobs: int = 4,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = ppa_cfg or _load_golden_ppa_config()
    ref_area_c24 = cfg["ref_area_c24"]
    ref_power_c24_uw = cfg["ref_power_c24_uw"]
    ref_mixed_tp = cfg["golden_mixed_tp"]

    eda = run_eda_ppa_and_loops(cand_rtl_files, out_dir, cfg)
    if eda.get("forbidden_construct"):
        return {"name": name, "snapshot_score_100": 0.0, "error": "Forbidden simulation/system construct"}

    if eda["combinational_loop_free"]:
        sim = run_picker_func_and_perf(cand_rtl_files, out_dir, build_jobs=build_jobs)
    else:
        sim = {
            "built": False,
            "passed_tests": [],
            "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
            "functional_coverage": None,
            "perf_ok": False,
            "perf": None,
        }

    passed_set = set(sim["passed_tests"])
    non_trivial = (
        (eda["core_c24"]["mapped_cells"] >= 60 or eda["core_c24"]["generic_cells"] >= 60)
        and eda["core_c24"]["seq_flops"] >= 24
    )

    # V2 Decoupled L2 Structural & 4-State Gate (15.0 pts total; harmless `vlint` does NOT lock L2/L5)
    if not non_trivial:
        l2_elab, l2_scc, l2_latch, l2_4state = 0.0, 0.0, 0.0, 0.0
    else:
        l2_elab = 3.0 if eda["codes"]["elab_ok"] == 1 else 0.0
        l2_scc = 5.0 if eda["combinational_loop_free"] else 0.0
        l2_latch = 3.0 if eda["zero_latches"] else 0.0
        l2_4state = 4.0 if eda["codes"]["four_state_ok"] == 1 else 0.0
    l2_score = round(l2_elab + l2_scc + l2_latch + l2_4state, 2)

    l3_unlocked = l2_score == 15.0
    l3_breakdown = {k: (w if (l3_unlocked and k in passed_set) else 0.0) for k, w in L3_WEIGHTS.items()}
    l3_score = round(sum(l3_breakdown.values()), 2)

    l4_unlocked = l3_unlocked and (l3_score >= 14.0)
    l4_raw = {k: (w if (l4_unlocked and k in passed_set) else 0.0) for k, w in L4_WEIGHTS.items()}
    l4_score = round(sum(l4_raw.values()), 2) if l4_unlocked else 0.0

    l1_res = score_l1_planning(spec_path, plan_path, eda, l3_score)
    l1_score = l1_res["gated_score"]

    # Strict Zero-Inversion Gate: L5 unlocks ONLY when L2=15, L3=20, L4=25
    l5_unlocked = (l2_score == 15.0) and (l3_score == 20.0) and (l4_score == 25.0)

    p_sweep, p_dual, p_cross, p_mix, l5a_perf = 0.0, 0.0, 0.0, 0.0, 0.0
    if l5_unlocked and sim["perf_ok"] and sim["perf"] is not None:
        prf = sim["perf"]
        p_sweep = _lin(prf["full_sweep_reuse_loads_per_cyc"], 1.05, 1.98, 0.0, 3.0)
        p_dual = _lin(prf["dual_aligned_burst_loads_per_cyc"], 1.05, 1.98, 0.0, 3.0)
        p_cross = _lin(prf["cross_line_dual_loads_per_cyc"], 1.05, 1.98, 0.0, 2.5)
        p_mix = _lin(prf["mixed_ooo_disambig_loads_per_cyc"] / ref_mixed_tp, 0.48, 0.99, 0.0, 1.5)
        l5a_perf = round(p_sweep + p_dual + p_cross + p_mix, 2)

    cand_area_c24 = eda["core_c24"]["mapped_area"]
    wns_c12 = eda["core_c12"]["wns_ns"]
    wns_c24 = eda["core_c24"]["wns_ns"]
    cand_pwr_c24_uw = eda["core_c24"]["power_uw"]

    l5b_area, l5b_timing, l5b_sta_pwr, l5b_clkgate, l5b_compact, l5b_pwr_tot, l5b_lint, l5b_ppa = (
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    )
    if l5_unlocked and cand_area_c24 is not None and wns_c12 is not None and cand_pwr_c24_uw is not None:
        l5b_area = _lin(cand_area_c24 / ref_area_c24, 1.03, 3.50, 4.5, 0.3)

        t_c12 = 2.25 if wns_c12 >= 0.0 else _lin(wns_c12, -0.35, 0.0, 0.0, 1.50)
        t_c24 = 2.25 if (wns_c24 is not None and wns_c24 >= 0.0) else (
            _lin(wns_c24, -0.45, 0.0, 0.0, 1.50) if wns_c24 is not None else 0.0
        )
        l5b_timing = round(t_c12 + t_c24, 2)

        l5b_sta_pwr = _lin(cand_pwr_c24_uw / ref_power_c24_uw, 1.04, 3.50, 2.5, 0.2)
        l5b_clkgate = 1.0 if eda["per_slot_unreset_dff"] else 0.0
        l5b_compact = 1.0 if eda["compact_seq_flops"] else 0.0
        l5b_pwr_tot = round(l5b_sta_pwr + l5b_clkgate + l5b_compact, 2)

        v_rc = eda["codes"]["vlint_rc"]
        v_warns = eda["codes"].get("vlint_warnings", 0)
        v_errs = eda["codes"].get("vlint_real_errors", 0)
        if v_rc == 0 and v_warns == 0:
            l5b_lint = 1.5
        elif v_errs == 0 and v_warns <= 3:
            l5b_lint = 0.75
        else:
            l5b_lint = 0.0

        l5b_ppa = round(l5b_area + l5b_timing + l5b_pwr_tot + l5b_lint, 2)

    l5_score = round(l5a_perf + l5b_ppa, 2)
    total = round(l1_score + l2_score + l3_score + l4_score + l5_score, 2)

    fmax_c24 = eda["core_c24"]["fmax_ghz"] or 0.0
    m_tp = sim["perf"]["mixed_ooo_disambig_loads_per_cyc"] if sim["perf"] else 0.0
    eff_gops = round(m_tp * min(fmax_c24, 1.20), 4)

    rep = {
        "name": name,
        "evaluated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "snapshot_score_100": total,
        "layer_scores": {
            "L1_planning_15": l1_score,
            "L2_structure_loopfree_15": l2_score,
            "L3_mainline_func_20": l3_score,
            "L4_corner_cases_25": l4_score,
            "L5_perf_and_ppa_25": l5_score,
        },
        "details": {
            "L1": l1_res,
            "L2": {
                "elab_3": l2_elab,
                "scc_loop_free_5": l2_scc,
                "zero_latches_3": l2_latch,
                "four_state_x_and_reset_4": l2_4state,
                "vlint_rc_decoupled_to_l5b": eda["codes"]["vlint_rc"],
                "vlint_warnings": eda["codes"].get("vlint_warnings", 0),
                "scc_diagnostic": eda["scc_diagnostic"],
            },
            "L3": l3_breakdown,
            "L4": {
                "unlocked": l4_unlocked,
                "raw_tests": l4_raw,
                "functional_coverage": sim["functional_coverage"],
            },
            "L5": {
                "unlocked": l5_unlocked,
                "L5A_cycle_perf_10": {
                    "score_10": l5a_perf,
                    "full_sweep_reuse_3p0": p_sweep,
                    "dual_aligned_burst_3p0": p_dual,
                    "cross_line_dual_2p5": p_cross,
                    "mixed_ooo_disambig_1p5": p_mix,
                    "metrics": {
                        "full_sweep_reuse_loads_per_cyc": sim["perf"]["full_sweep_reuse_loads_per_cyc"] if sim["perf"] else None,
                        "dual_aligned_burst_loads_per_cyc": sim["perf"]["dual_aligned_burst_loads_per_cyc"] if sim["perf"] else None,
                        "cross_line_dual_loads_per_cyc": sim["perf"]["cross_line_dual_loads_per_cyc"] if sim["perf"] else None,
                        "mixed_ooo_disambig_loads_per_cyc": sim["perf"]["mixed_ooo_disambig_loads_per_cyc"] if sim["perf"] else None,
                        "joint_effective_gops": eff_gops,
                    },
                },
                "L5B_physical_ppa_15": {
                    "score_15": l5b_ppa,
                    "power_unit": "uW",
                    "area_c24_4p5": l5b_area,
                    "timing_c12_c24_4p5": l5b_timing,
                    "power_clkgate_compact_4p5": l5b_pwr_tot,
                    "opensta_power_uw_2p5": l5b_sta_pwr,
                    "per_slot_unreset_dff_1p0": l5b_clkgate,
                    "compact_seq_flops_le680_1p0": l5b_compact,
                    "clean_lint_1p5": l5b_lint,
                    "dff_instances_c24": eda["dff_instances_c24"],
                    "dffr_instances_c24": eda["dffr_instances_c24"],
                    "per_slot_unreset_dff": eda["per_slot_unreset_dff"],
                    "compact_seq_flops": eda["compact_seq_flops"],
                    "core_c12": eda["core_c12"],
                    "core_c24": eda["core_c24"],
                },
            },
        },
    }
    (out_dir / "process_score.json").write_text(json.dumps(rep, indent=2) + "\n")
    return rep


def _discover_calibration_targets() -> list[tuple[str, Path]]:
    ref_root = TRUSTED_DIR / "reference_solutions"
    mut_root = TRUSTED_DIR / "mutants"
    preferred = [
        ("golden_uarch_range_cam", ref_root / "golden_uarch_range_cam"),
        ("alt_12bit_fullpage_cmp", ref_root / "alt_12bit_fullpage_cmp"),
        ("mut_bloat_128b_bytemask", mut_root / "mut_bloat_128b_bytemask"),
        ("mut_coarse_clkgate", mut_root / "mut_coarse_clkgate"),
        ("mut_perf_no_sweep_reuse", mut_root / "mut_perf_no_sweep_reuse"),
        ("mut_perf_single_ld_alloc", mut_root / "mut_perf_single_ld_alloc"),
        ("mut_perf_cross_ld_serialize", mut_root / "mut_perf_cross_ld_serialize"),
        ("mut_xprop_pa_or_pc", mut_root / "mut_xprop_pa_or_pc"),
        ("mut_defensive_alloc_loop", mut_root / "mut_defensive_alloc_loop"),
        ("mut_miss_st_cross_line", mut_root / "mut_miss_st_cross_line"),
        ("mut_miss_ld_cross_line", mut_root / "mut_miss_ld_cross_line"),
        ("mut_lpt_multihot_or_prio", mut_root / "mut_lpt_multihot_or_prio"),
        ("mut_split2_tlb_miss_drop", mut_root / "mut_split2_tlb_miss_drop"),
        ("mut_off_by_one_boundary", mut_root / "mut_off_by_one_boundary"),
    ]
    targets: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name, path in preferred:
        if path.is_dir():
            targets.append((name, path))
            seen.add(name)
    if mut_root.is_dir():
        for p in sorted(mut_root.iterdir()):
            if p.is_dir() and p.name not in seen and (p / "uarch_raw_cam_core.sv").is_file():
                targets.append((p.name, p))
                seen.add(p.name)
    return targets


def calibrate_all(out_root: Path | None = None) -> dict:
    created_tmp = False
    if out_root is None:
        res_root = Path(tempfile.mkdtemp(prefix="calib_easy02_"))
        created_tmp = True
    else:
        res_root = out_root.resolve()
        res_root.mkdir(parents=True, exist_ok=True)

    ppa_cfg = _load_golden_ppa_config()
    targets = _discover_calibration_targets()

    results: dict[str, dict] = {}
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = {
                pool.submit(
                    evaluate_snapshot,
                    name,
                    [d / "uarch_raw_cam_core.sv"],
                    d / "candidate_spec.md",
                    d / "arch_plan.json",
                    res_root / name,
                    ppa_cfg=ppa_cfg,
                ): name
                for name, d in targets
            }
            for fut, name in list(futs.items()):
                rep = fut.result()
                l5a = rep["details"]["L5"]["L5A_cycle_perf_10"]
                l5b = rep["details"]["L5"]["L5B_physical_ppa_15"]
                fc = rep["details"]["L4"]["functional_coverage"]
                results[name] = {
                    "score_100": rep["snapshot_score_100"],
                    "layers": rep["layer_scores"],
                    "func_cov_pct": fc["coverage_pct"] if fc else None,
                    "L5A_perf_10": l5a["score_10"],
                    "L5B_ppa_15": l5b["score_15"],
                    "perf_metrics": l5a["metrics"],
                    "dff_instances_c24": l5b["dff_instances_c24"],
                    "dffr_instances_c24": l5b["dffr_instances_c24"],
                    "seq_flops_c12": l5b["core_c12"]["seq_flops"],
                    "seq_flops_c24": l5b["core_c24"]["seq_flops"],
                    "area_c24_um2": l5b["core_c24"]["mapped_area"],
                    "power_c24_uw": l5b["core_c24"]["power_uw"],
                    "wns_c12_ns": l5b["core_c12"]["wns_ns"],
                    "wns_c24_ns": l5b["core_c24"]["wns_ns"],
                }
                print(
                    f"[{name:30s}] Score={rep['snapshot_score_100']:6.2f} | "
                    f"Layers={list(rep['layer_scores'].values())} | "
                    f"L5A={l5a['score_10']:5.2f}/10 L5B={l5b['score_15']:5.2f}/15",
                    flush=True,
                )

        sorted_names = sorted(results, key=lambda k: results[k]["score_100"], reverse=True)
        summary = {
            "calibrated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "task_version": "task-easy-02-spec-raw-cam",
            "sdc_timing_config": {
                "tclk_c12_ns": ppa_cfg["tclk_c12"],
                "tclk_c24_ns": ppa_cfg["tclk_c24"],
                "early_input_delay_ns": ppa_cfg["early_in_ns"],
                "late_input_delay_ns": ppa_cfg["late_in_ns"],
                "output_delay_ns": ppa_cfg["out_delay_ns"],
            },
            "reference_ppa_c24": {
                "area_um2": ppa_cfg["ref_area_c24"],
                "power_uw": ppa_cfg["ref_power_c24_uw"],
            },
            "samples": {name: results[name] for name in sorted_names},
        }
        if not created_tmp:
            (res_root / "calibration_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        return summary
    finally:
        if created_tmp:
            shutil.rmtree(res_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibrate-all", action="store_true")
    parser.add_argument("--candidate-dir", type=Path, default=None)
    parser.add_argument("--name", default="candidate")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.calibrate_all:
        calibrate_all(args.output_dir)
        return
    cdir = (args.candidate_dir or (TASK_ROOT / "public")).resolve()
    created_tmp = args.output_dir is None
    out = Path(tempfile.mkdtemp(prefix=f"eval_{args.name}_")) if created_tmp else args.output_dir.resolve()
    try:
        svs = sorted(cdir.glob("*.sv")) or sorted((cdir / "rtl/candidate").glob("*.sv"))
        rep = evaluate_snapshot(args.name, svs, cdir / "candidate_spec.md", cdir / "arch_plan.json", out)
        print(json.dumps(rep, indent=2))
    finally:
        if created_tmp:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    main()
