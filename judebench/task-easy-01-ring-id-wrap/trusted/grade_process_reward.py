#!/usr/bin/env python3
"""Upgraded V2 Five-Layer Zero-Inversion Process-Reward Grader (`grade_process_reward.py`)
for `task-easy-01-ring-id-wrap`.

V2 Updates:
  1. Gate decoupling: `verilator --lint-only -Wall` warnings are strictly decoupled from the `L2`
     hard gate and `L5` unlock condition; lint hygiene only affects the `1.5`-pt sub-score in `L5.B`.
  2. Honest front-end / loop / 4-state diagnostics: separates Slang elaboration errors, true Yosys
     `scc` combinational loops, `vvp` simulation timeouts, and 4-state `'bx` / async-reset failures,
     with automatic Yosys V2005 blackbox fallback when native `iverilog` rejects valid SV2012 syntax.
  3. Safe synthesis: enforces `synth -top uarch_stid_wrap_core -nofsm -noabc -noshare` to avoid
     spurious Yosys FSM recoding bloat or extraction hangs.
  4. Explicit power units: reports OpenSTA vectorless (`activity=0.15, duty=0.5`) power in `µW`
     (`power_uw`) along with activity-propagation convergence status.

Layers (100 points total):
  - L1 (15 pts): Stage-1 Parent Contract Extraction, Cross-Boundary Handshake Loop (`st_fire_grant_i`) &
                 Unreset `uarch_dff` Tag-Bus X-Isolation Hazards, Multi-Lap Age/Wrap & Non-Pow2 Ring Strategy,
                 4-Stage RMW Drain Sweep & Branch Rollback Strategy, Mermaid Diagram & s12/s20 Flop Prediction (+-25%).
  - L2 (15 pts): Multi-Scale Elaboration (`s12`: SB=12/RAW=8, `s20`: SB=20/RAW=16) [3.0], Flattened Parent+Core
                 Yosys `scc=0` [6.0], Zero Latches & No Multi-Driver [3.0], and 4-State Unreset `uarch_dff`
                 X-Isolation + Clockless Async Reset [3.0].
  - L3 (20 pts): Dual-Store Ring Allocation, Non-Pow2 Tail Wrap (`0` & Jump-`1`), and 4-Stage RMW Drain Sweep (3 tests).
  - L4 (25 pts): >1-Lap Same-Slot Anti-Alias (kills 1-bit wrap), 4-Quadrant `11->00` Drain Sweep, Selective `br_flush`
                 Rollback Across Wrap, Concurrent Sweep+Alloc & 650-Cycle Multi-Lap Stress (5 tests; L3 >= 14).
  - L5 (25 pts): Unlocked ONLY when L2=15, L3=20, L4=25 (strict zero rank inversion):
      * L5.A (10 pts): Three Cycle-Accurate Performance Corners (with `abs_id` referee active):
                       - Perf 1: Full-SB Same-Cycle `st_commit` Bypass Dual-Store Stream [3.5 pts]
                       - Perf 2: Full-RAW Same-Cycle `st_l1d_done` Drain-Sweep Bypass Load Stream [3.5 pts]
                       - Perf 3: Odd-Track Cross-Tail Continuous Dual-Step + Mixed LSU IPC [3.0 pts]
      * L5.B (15 pts): ASAP7 7nm `s12` & `s20` @ `1.00 ns` (`1.00 GHz`, `0.25 ns` late arrival on
                       `agu0_vld_i`, `agu1_vld_i`, `br_flush_vld_i`, `st_fire_grant_i`):
                       `s20` Area (4.5), `s12+s20` 1.00 GHz Timing (4.5), OpenSTA `s20` Power_uW (2.5) +
                       Per-Slot Clock-Gating (1.0) + `s20 seq_flops <= 230` Compactness (1.0), Clean Lint (1.5).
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
import uuid
import xml.etree.ElementTree as ET


TASK_ROOT = Path(__file__).resolve().parent.parent
TRUSTED_DIR = TASK_ROOT / "trusted"
PPA_IMAGE = "judebench-ppa:v1"
TARGET_CLK_BY_SCALE = {12: 1.00, 20: 1.00}
SCALE_RAW_ENTRIES = {12: 8, 20: 16}
TAG_W = 16
GOLDEN_MIXED_IPC_DEFAULT = 1.5458
POWER_ACTIVITY = 0.15
POWER_DUTY = 0.50
POWER_MODEL_TAG = "vectorless_static_input_propagation_proxy_activity_0.15_duty_0.5"

L3_WEIGHTS = {
    "test_l3_01_basic_dual_alloc_and_raw_age_filter": 6.0,
    "test_l3_02_non_pow2_tail_wrap_zero_and_jump_one": 7.0,
    "test_l3_03_rmw_4stage_drain_sweep_and_first_wrap": 7.0,
}

L4_WEIGHTS = {
    "test_l4_01_over_one_lap_same_phys_slot_anti_alias": 6.0,
    "test_l4_02_four_quadrant_11_to_00_drain_sweep": 5.0,
    "test_l4_03_branch_flush_selective_rollback_across_wrap": 5.0,
    "test_l4_04_concurrent_drain_sweep_and_load_alloc": 4.0,
    "test_l4_05_600cyc_multi_lap_realistic_stress_100cov": 5.0,
}


def _docker_prefix() -> list[str]:
    return shlex.split(os.environ.get("JUDEBENCH_DOCKER_COMMAND", "sudo -n docker"))


def _load_golden_ppa_refs() -> tuple[float, float]:
    """Load Golden `s20` (`SB_SIZE=20, RAW_ENTRIES=16`) reference area (um^2) & power (uW) from `golden_ppa_summary.json`."""
    ppa_json = TRUSTED_DIR / "golden_reports/golden_ppa_summary.json"
    if ppa_json.is_file():
        try:
            data = json.loads(ppa_json.read_text())
            g = data.get("golden_uarch_dual_wrap", {})
            s20 = g.get("s20") or g.get("sb20") or g.get("core_s20") or {}
            area = s20.get("area_um2") or s20.get("mapped_area")
            pwr = s20.get("power_uw") or s20.get("power_nw")
            if area and pwr:
                return float(area), float(pwr)
        except Exception:
            pass
    return 356.044, 542.81


def _load_golden_mixed_ipc() -> float:
    ppa_json = TRUSTED_DIR / "golden_reports/golden_ppa_summary.json"
    if ppa_json.is_file():
        try:
            val = json.loads(ppa_json.read_text()).get("golden_mixed_lsu_ipc_avg")
            if val and float(val) > 0:
                return float(val)
        except Exception:
            pass
    return GOLDEN_MIXED_IPC_DEFAULT


def _parse_power_report(pfile: Path, sta_log_file: Path | None = None) -> tuple[float | None, bool, str]:
    """Parse OpenSTA `report_power` Total power into `µW` (`power_uw`) and inspect
    static activity propagation convergence status."""
    if not pfile.is_file():
        return None, False, "NOT_EXECUTED"
    txt = pfile.read_text(errors="replace")
    log_txt = sta_log_file.read_text(errors="replace") if (sta_log_file and sta_log_file.is_file()) else ""
    combined_low = (txt + "\n" + log_txt).lower()

    has_nonconv_warn = (
        ("did not converge" in combined_low)
        or ("not converge" in combined_low)
        or ("nan" in txt.lower())
    )

    # OpenSTA `report_power` prints Total in Watts (`Power (Watts)`) -> 1 W = 1e6 uW;
    # if header explicitly specifies `(mW)`, scale by 1e3.
    unit_scale = 1e3 if "(mw)" in txt.lower() else 1e6
    val_uw: float | None = None
    for ln in txt.splitlines():
        if ln.strip().startswith("Total"):
            parts = ln.split()
            if len(parts) >= 5:
                try:
                    val_uw = round(float(parts[4]) * unit_scale, 2)
                    break
                except ValueError:
                    val_uw = None

    if val_uw is None:
        return None, False, "REPORT_PARSE_FAILED"
    if "warning 2402" in combined_low or has_nonconv_warn:
        return val_uw, False, "BOUNDED_50PASS_PROXY_WARN_2402"
    return val_uw, True, "CONVERGED"


def run_eda_ppa_and_loops(cand_rtl_files: list[Path], out_dir: Path) -> dict:
    eda_dir = out_dir / "eda"
    staged_cand = eda_dir / "candidate"
    staged_cand.mkdir(parents=True, exist_ok=True)

    for f in cand_rtl_files:
        raw_txt = f.read_text(errors="replace")
        stripped = re.sub(r"//.*?$|/\*.*?\*/", "", raw_txt, flags=re.MULTILINE | re.DOTALL)
        if re.search(
            r"\$(finish|stop|fatal|system)\b|\bimport\s+\"DPI|\btb_stid_wrap_four_state\b|\bSTIDWrapSuite\b",
            stripped,
        ):
            return {"forbidden_construct": True}
        for ln in stripped.splitlines():
            if "`include" in ln and ("uarch_dff" in ln):
                return {"forbidden_construct": True, "reason": "Must not `include shared uarch_dff/uarch_dffr modules"}

    for f in cand_rtl_files:
        shutil.copy2(f, staged_cand / f.name)

    cand_in_container = " ".join(f"/out/eda/candidate/{f.name}" for f in cand_rtl_files)
    uid_gid = f"{os.getuid()}:{os.getgid()}"
    cname = f"jb_stideda_{os.getpid()}_{uuid.uuid4().hex[:10]}"

    script = f"""
set -e
WORK=/tmp/stid_wrap_eda
mkdir -p "$WORK"
cd "$WORK"

LIB="/opt/judebench-pdk/asap7sc7p5t_28_RVT_TT_nldm_merged.lib"
SHARED="/task/public/rtl/shared/uarch_dff.sv /task/public/rtl/shared/uarch_dffr.sv"
PARENT="/task/public/rtl/parent/uarch_stid_wrap_parent.sv"
TB_SV="/task/trusted/wrappers/tb_stid_wrap_four_state.sv"
CAND="{cand_in_container}"

set +e
rm -f /out/eda/*.log /out/eda/*.json /out/eda/*.txt /out/eda/*.v

# 1. Verilator `-Wall` Lint Hygiene (Decoupled from L2 hard gate; scored in L5.B 1.5 pts)
vlint_rc=0
> /out/eda/verilator_lint.log
for pair in "12 8" "20 16"; do
  set -- $pair
  sb=$1; rw=$2
  timeout -k 2s 30s verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNOPTFLAT \\
    -GSB_SIZE=$sb -GRAW_ENTRIES=$rw -GTAG_W={TAG_W} -I/task/public/rtl/shared \\
    --top-module uarch_stid_wrap_parent \\
    $SHARED $CAND $PARENT >> /out/eda/verilator_lint.log 2>&1
  rc=$?
  if [ "$rc" -ne 0 ]; then vlint_rc=$rc; fi
done
vlint_warns=$(grep -c "^%Warning" /out/eda/verilator_lint.log || true)

# 2. Dual-Scale Yosys `read_slang` Elaboration + Flattened `scc -expect 0` + Multi-Driver Audit
elab_ok=1
scc_checked=0
scc_rc=0
multidrv_err=0
> /out/eda/yosys_elab.log
> /out/eda/yosys_scc.log
for pair in "12 8" "20 16"; do
  set -- $pair
  sb=$1; rw=$2
  timeout -k 3s 60s yosys -p "
    read_slang --allow-use-before-declare -I /task/public/rtl/shared --top uarch_stid_wrap_parent -G SB_SIZE=$sb -G RAW_ENTRIES=$rw -G TAG_W={TAG_W} $SHARED $CAND $PARENT
    hierarchy -check -top uarch_stid_wrap_parent
    proc; opt_clean
  " >> /out/eda/yosys_elab.log 2>&1
  if [ $? -ne 0 ]; then
    elab_ok=0
  else
    scc_checked=1
    timeout -k 3s 60s yosys -p "
      read_slang --allow-use-before-declare -I /task/public/rtl/shared --top uarch_stid_wrap_parent -G SB_SIZE=$sb -G RAW_ENTRIES=$rw -G TAG_W={TAG_W} $SHARED $CAND $PARENT
      proc; flatten; opt_clean; check; scc -expect 0
    " >> /out/eda/yosys_scc.log 2>&1 || scc_rc=1
  fi
done
if grep -qi "multiple conflicting drivers" /out/eda/yosys_elab.log /out/eda/yosys_scc.log; then
  multidrv_err=1
fi

# 3. Upgraded V2 4-State `'bx` & Clockless Async-Reset Check (Native Icarus first, Yosys BB V2005 fallback)
> /out/eda/four_state.log
used_yosys_v2005_fallback=0
raw_iverilog_compile_rc=0
raw_iverilog_run_rc=0
compile_timeout=0
run_timeout=0
four_state_ok=1

if [ "$elab_ok" -eq 0 ]; then
  echo "[SKIP] Slang front-end elaboration failed; skipping 4-state simulation." >> /out/eda/four_state.log
  four_state_ok=0
  raw_iverilog_compile_rc=99
  raw_iverilog_run_rc=99
elif [ "$scc_rc" -ne 0 ]; then
  echo "[SKIP] True combinational SCC loop detected by Yosys; skipping 4-state simulation." >> /out/eda/four_state.log
  four_state_ok=0
  raw_iverilog_compile_rc=99
  raw_iverilog_run_rc=99
else
  for pair in "12 8" "20 16"; do
    set -- $pair
    sb=$1; rw=$2
    rm -f "$WORK/tb_s$sb.vvp"
    timeout -k 2s 25s iverilog -g2012 -DVAL_SENSITIZE -s tb_stid_wrap_four_state \\
      -P tb_stid_wrap_four_state.SB_SIZE=$sb -P tb_stid_wrap_four_state.RAW_ENTRIES=$rw -P tb_stid_wrap_four_state.TAG_W={TAG_W} \\
      -I /task/public/rtl/shared -o "$WORK/tb_s$sb.vvp" \\
      $SHARED $CAND $PARENT "$TB_SV" >> /out/eda/four_state.log 2>&1
    crc=$?
    if [ "$crc" -ne 0 ]; then raw_iverilog_compile_rc=$crc; fi
    if [ "$crc" -eq 124 ] || [ "$crc" -eq 137 ]; then compile_timeout=1; fi

    need_fb=0
    if [ "$crc" -eq 0 ] && [ -f "$WORK/tb_s$sb.vvp" ]; then
      timeout -k 2s 15s vvp "$WORK/tb_s$sb.vvp" >> /out/eda/four_state.log 2>&1
      vrc=$?
      if [ "$vrc" -ne 0 ]; then raw_iverilog_run_rc=$vrc; fi
      if [ "$vrc" -eq 124 ] || [ "$vrc" -eq 137 ]; then
        run_timeout=1
        need_fb=1
      elif [ "$vrc" -ne 0 ]; then
        four_state_ok=0
      fi
    else
      need_fb=1
    fi

    if [ "$need_fb" -eq 1 ]; then
      used_yosys_v2005_fallback=1
      echo "[FALLBACK SB=$sb] Running Yosys blackbox V2005 fallback for Icarus compatibility..." >> /out/eda/four_state.log
      fb_ok=1
      timeout -k 2s 60s yosys -q -p "
        read_slang --keep-hierarchy --allow-use-before-declare -I /task/public/rtl/shared --top uarch_stid_wrap_core -G SB_SIZE=$sb -G RAW_ENTRIES=$rw -G TAG_W={TAG_W} $SHARED $CAND
        write_json $WORK/hier_s$sb.json
        setattr -mod -set blackbox 1 uarch_dff\\$* uarch_dffr\\$*
        proc; flatten; bmuxmap; demuxmap; bwmuxmap; opt_muxtree; opt_expr; opt_merge; opt_clean
        write_verilog -noattr $WORK/cand_fb_s$sb.v
      " >> /out/eda/four_state.log 2>&1 || fb_ok=0
      if [ "$fb_ok" -eq 1 ]; then
        python3 - "$PARENT" "$WORK" "$sb" <<'PYFB'
import json, re, sys
from pathlib import Path
parent_txt = Path(sys.argv[1]).read_text()
work = Path(sys.argv[2])
sb = sys.argv[3]
hj = json.loads((work / f"hier_s{{sb}}.json").read_text())["modules"]
vtxt = (work / f"cand_fb_s{{sb}}.v").read_text()
shims = []
for mname, mod in sorted(hj.items(), key=lambda kv: len(kv[0]), reverse=True):
    if mname.startswith("uarch_dff$") or mname.startswith("uarch_dffr$"):
        safe = f"s{{sb}}_prim_{{len(shims)}}"
        w = len(mod["ports"]["q"]["bits"])
        vtxt = vtxt.replace("\\\\" + mname + " ", safe + " ").replace(mname + " ", safe + " ")
        if mname.startswith("uarch_dffr$"):
            shims.append(
                f"module {{safe}}(input reset, input clk, input en, input [{{w-1}}:0] din, output [{{w-1}}:0] q); "
                f"uarch_dffr #(.W({{w}})) u0(.reset(reset), .clk(clk), .en(en), .din(din), .q(q)); endmodule"
            )
        else:
            shims.append(
                f"module {{safe}}(input clk, input en, input [{{w-1}}:0] din, output [{{w-1}}:0] q); "
                f"uarch_dff #(.W({{w}})) u0(.clk(clk), .en(en), .din(din), .q(q)); endmodule"
            )
(work / f"cand_fb_s{{sb}}.v").write_text(vtxt)
(work / f"shims_s{{sb}}.sv").write_text("\\n".join(shims) + "\\n")
p, n = re.subn(
    r"\\buarch_stid_wrap_core\\s*#\\s*\\(.*?\\)\\s*u_stid_wrap_core\\s*\\(",
    "uarch_stid_wrap_core u_stid_wrap_core (",
    parent_txt, count=1, flags=re.S,
)
assert n == 1
(work / f"parent_fb_s{{sb}}.sv").write_text(p)
PYFB
        rm -f "$WORK/tb_fb_s$sb.vvp"
        timeout -k 2s 60s iverilog -g2012 -DVAL_SENSITIZE -s tb_stid_wrap_four_state \\
          -P tb_stid_wrap_four_state.SB_SIZE=$sb -P tb_stid_wrap_four_state.RAW_ENTRIES=$rw -P tb_stid_wrap_four_state.TAG_W={TAG_W} \\
          -I /task/public/rtl/shared -o "$WORK/tb_fb_s$sb.vvp" \\
          $SHARED "$WORK/shims_s$sb.sv" "$WORK/cand_fb_s$sb.v" "$WORK/parent_fb_s$sb.sv" "$TB_SV" >> /out/eda/four_state.log 2>&1
        if [ $? -eq 0 ] && [ -f "$WORK/tb_fb_s$sb.vvp" ]; then
          run_timeout=0
          timeout -k 2s 20s vvp "$WORK/tb_fb_s$sb.vvp" >> /out/eda/four_state.log 2>&1
          fb_vrc=$?
          if [ "$fb_vrc" -eq 124 ] || [ "$fb_vrc" -eq 137 ]; then run_timeout=1; four_state_ok=0; fi
          if [ "$fb_vrc" -ne 0 ]; then four_state_ok=0; fi
        else
          four_state_ok=0
        fi
      else
        four_state_ok=0
      fi
    fi
  done

  pass_cnt=$(grep -c "PASS_FOUR_STATE" /out/eda/four_state.log || true)
  fail_cnt=$(grep -c "FAIL_FOUR_STATE" /out/eda/four_state.log || true)
  if [ "$pass_cnt" -lt 2 ] || [ "$fail_cnt" -gt 0 ]; then
    four_state_ok=0
  fi
fi

# 4. Shared Primitive Audit (`uarch_dff` / `uarch_dffr`)
cat > "$WORK/bb_shared.sv" <<BBEOF
(* blackbox *) module uarch_dff #(parameter W=2) (input wire clk, en, input wire [W-1:0] din, output reg [W-1:0] q); endmodule
(* blackbox *) module uarch_dffr #(parameter W=2) (input wire reset, clk, en, input wire [W-1:0] din, output reg [W-1:0] q); endmodule
BBEOF
for pair in "12 8" "20 16"; do
  set -- $pair
  sb=$1; rw=$2
  timeout -k 3s 45s yosys -q -p "
    read_slang --allow-use-before-declare -I /task/public/rtl/shared --top uarch_stid_wrap_core -G SB_SIZE=$sb -G RAW_ENTRIES=$rw -G TAG_W={TAG_W} $WORK/bb_shared.sv $CAND
    proc; opt_clean
    tee -o /out/eda/core_hier_s$sb.json stat -json
  " >> /out/eda/yosys_hier.log 2>&1 || true
done

# 5. ASAP7 7nm Synthesis (`synth -nofsm`) + OpenSTA (`1.00 ns`, `0.25 ns` late inputs) + Power_uW
sta_rc=99
if [ "$elab_ok" -eq 1 ]; then
  for pair in "12 8" "20 16"; do
    set -- $pair
    sb=$1; rw=$2
    TCLK=1.00
    timeout -k 3s 90s yosys -p "
      read_slang --allow-use-before-declare -I /task/public/rtl/shared --top uarch_stid_wrap_core -G SB_SIZE=$sb -G RAW_ENTRIES=$rw -G TAG_W={TAG_W} $SHARED $CAND
      hierarchy -check -top uarch_stid_wrap_core
      synth -top uarch_stid_wrap_core -nofsm -noabc -noshare
      tee -o /out/eda/core_generic_s$sb.json stat -json
      dfflibmap -liberty $LIB
      abc -liberty $LIB -script +strash,dc2,dretime,strash,;&get,-n,;&dch,-f,;&nf,;&put
      clean -purge
      hilomap -hicell TIEHIx1_ASAP7_75t_R H -locell TIELOx1_ASAP7_75t_R L
      autoname
      tee -o /out/eda/core_mapped_s$sb.json stat -json -liberty $LIB
      write_verilog -noattr -noexpr -nodec $WORK/core_mapped_s$sb.v
    " > /out/eda/yosys_core_s$sb.log 2>&1 || true

    if [ "$scc_rc" -eq 0 ] && [ -f "$WORK/core_mapped_s$sb.v" ]; then
      cat > "$WORK/sta_core_s$sb.tcl" <<TCLEOF
read_liberty "$LIB"
read_verilog "$WORK/core_mapped_s$sb.v"
link_design uarch_stid_wrap_core
set_cmd_units -time ns -capacitance pF -resistance kOhm -voltage V -current mA -power mW -distance um
create_clock -name clk -period $TCLK [get_ports clk]
set_input_delay 0.05 -clock clk [all_inputs -no_clocks]
set_input_delay 0.25 -clock clk [get_ports {{agu0_vld_i agu1_vld_i br_flush_vld_i st_fire_grant_i}}]
set_false_path -from [get_ports reset_i]
set_output_delay 0.05 -clock clk [all_outputs]
set_power_activity -input -activity {POWER_ACTIVITY} -duty {POWER_DUTY}
report_checks -path_delay max -group_path_count 3 -digits 4 > /out/eda/sta_top3_s$sb.txt
report_worst_slack -max -digits 6 > /out/eda/sta_wns_s$sb.txt
report_power -digits 6 > /out/eda/sta_power_s$sb.txt
exit
TCLEOF
      timeout -k 3s 45s sta -no_splash "$WORK/sta_core_s$sb.tcl" > /out/eda/opensta_s$sb.log 2>&1
      rc=$?
      if [ "$sb" -eq 20 ]; then sta_rc=$rc; fi
    fi
  done
fi

cat > /out/eda/exit_codes.json <<JSONEOF
{{
  "vlint_rc": $vlint_rc,
  "vlint_warnings": $vlint_warns,
  "elab_ok": $elab_ok,
  "scc_checked": $scc_checked,
  "scc_rc": $scc_rc,
  "multidrv_err": $multidrv_err,
  "four_state_ok": $four_state_ok,
  "four_state_diag": {{
    "used_yosys_v2005_fallback": $used_yosys_v2005_fallback,
    "raw_iverilog_compile_rc": $raw_iverilog_compile_rc,
    "raw_iverilog_run_rc": $raw_iverilog_run_rc,
    "compile_timeout_flag": $compile_timeout,
    "run_timeout_flag": $run_timeout
  }},
  "sta_rc": $sta_rc
}}
JSONEOF
"""
    cmd = _docker_prefix() + [
        "run", "--rm", "--name", cname, "--network", "none",
        "--cpus=2.5", "--memory=4g", "--memory-swap=4g", "--pids-limit=256",
        "--user", uid_gid,
        "-v", f"{TASK_ROOT}:/task:ro", "-v", f"{out_dir}:/out:rw",
        PPA_IMAGE, "bash", "-lc", script,
    ]
    timed_out = False
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=360)
        if proc.returncode != 0 and not (eda_dir / "exit_codes.json").is_file():
            timed_out = True
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        subprocess.run(_docker_prefix() + ["rm", "-f", cname], capture_output=True)

    if timed_out or not (eda_dir / "exit_codes.json").is_file():
        (eda_dir / "yosys_core_s20.log").write_text(
            "ERROR: Synthesis/EDA container exceeded 4GB memory or 360s timeout.\n"
        )
        codes = {
            "vlint_rc": 1,
            "vlint_warnings": 99,
            "elab_ok": 0,
            "scc_checked": 0,
            "scc_rc": 1,
            "multidrv_err": 0,
            "four_state_ok": 0,
            "four_state_diag": {
                "used_yosys_v2005_fallback": 0,
                "raw_iverilog_compile_rc": 124,
                "raw_iverilog_run_rc": 124,
                "compile_timeout_flag": 1,
                "run_timeout_flag": 1,
                "failure_category": "CONTAINER_OR_EDA_TIMEOUT",
            },
            "sta_rc": 99,
        }
    else:
        codes = json.loads((eda_dir / "exit_codes.json").read_text())
        fsd = codes.setdefault("four_state_diag", {})
        if codes.get("four_state_ok") == 1:
            fsd["failure_category"] = "PASS"
        elif codes.get("elab_ok") == 0:
            fsd["failure_category"] = "FRONTEND_SYNTAX_OR_ELAB_ERROR"
        elif codes.get("scc_rc") != 0:
            fsd["failure_category"] = "TRUE_SCC_COMBINATIONAL_LOOP"
        elif fsd.get("run_timeout_flag"):
            fsd["failure_category"] = "SIM_RUN_TIMEOUT"
        elif fsd.get("compile_timeout_flag"):
            fsd["failure_category"] = "COMPILE_TIMEOUT"
        else:
            fsd["failure_category"] = "FOUR_STATE_X_OR_ASYNC_RESET_FAIL"

    def _prim_counts(sb: int) -> tuple[int, int]:
        hp = eda_dir / f"core_hier_s{sb}.json"
        if not hp.is_file():
            return 0, 0
        by_t = dict(json.loads(hp.read_text()).get("design", {}).get("num_cells_by_type", {}))
        d_cnt = sum(v for k, v in by_t.items() if ("uarch_dff" in k) and ("uarch_dffr" not in k))
        dr_cnt = sum(v for k, v in by_t.items() if "uarch_dffr" in k)
        return d_cnt, dr_cnt

    dff_inst_s12, dffr_inst_s12 = _prim_counts(12)
    dff_inst_s20, dffr_inst_s20 = _prim_counts(20)

    def _core_stats(sb: int) -> dict:
        gen_p = eda_dir / f"core_generic_s{sb}.json"
        map_p = eda_dir / f"core_mapped_s{sb}.json"
        wns_p = eda_dir / f"sta_wns_s{sb}.txt"
        pwr_p = eda_dir / f"sta_power_s{sb}.txt"
        sta_log_p = eda_dir / f"opensta_s{sb}.log"
        pwr_uw, pwr_conv, pwr_status = _parse_power_report(pwr_p, sta_log_p)
        st: dict = {
            "latches": 0,
            "seq_flops": 0,
            "mapped_cells": 0,
            "mapped_area": None,
            "wns_ns": None,
            "critical_path_ns": None,
            "fmax_ghz": None,
            "power_uw": pwr_uw,
            "power_model": POWER_MODEL_TAG,
            "power_activity_factor": POWER_ACTIVITY,
            "power_propagation_converged": pwr_conv,
            "power_convergence_status": pwr_status,
        }
        if gen_p.is_file():
            by_t = json.loads(gen_p.read_text()).get("design", {}).get("num_cells_by_type", {})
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
                crit = round(TARGET_CLK_BY_SCALE[sb] - wns, 5)
                st["wns_ns"] = wns
                st["critical_path_ns"] = crit
                if crit > 0:
                    st["fmax_ghz"] = round(1.0 / crit, 3)
        return st

    s12_s = _core_stats(12)
    s20_s = _core_stats(20)
    elab_log = (eda_dir / "yosys_elab.log").read_text(errors="replace") if (eda_dir / "yosys_elab.log").is_file() else ""
    scc_log = (eda_dir / "yosys_scc.log").read_text(errors="replace") if (eda_dir / "yosys_scc.log").is_file() else ""
    elab_diag = "\n".join(ln for ln in elab_log.splitlines() if "error:" in ln.lower())[-500:]
    scc_diag = "\n".join(ln for ln in scc_log.splitlines() if "SCC" in ln or "loop" in ln.lower())[-500:]

    zero_latches = (s12_s["latches"] == 0) and (s20_s["latches"] == 0) and (codes.get("multidrv_err", 0) == 0)
    per_slot_clkgate = ((dffr_inst_s20 + dff_inst_s20) >= 16) and zero_latches
    compact_seq_flops = (0 < s20_s["seq_flops"] <= 230) and zero_latches
    comb_loop_free = (codes["elab_ok"] == 1) and (codes["scc_rc"] == 0)

    return {
        "forbidden_construct": False,
        "codes": codes,
        "combinational_loop_free": comb_loop_free,
        "zero_latches_and_no_multidriver": zero_latches,
        "elab_diagnostic": elab_diag,
        "scc_diagnostic": scc_diag,
        "dff_instances_s12": dff_inst_s12,
        "dffr_instances_s12": dffr_inst_s12,
        "dff_instances_s20": dff_inst_s20,
        "dffr_instances_s20": dffr_inst_s20,
        "per_slot_clkgate": per_slot_clkgate,
        "compact_seq_flops": compact_seq_flops,
        "core_s12": s12_s,
        "core_s20": s20_s,
    }


def run_picker_func_and_perf(cand_rtl_files: list[Path], out_dir: Path, build_jobs: int = 4) -> dict:
    sim_dir = out_dir / "sim"
    wave_dir = sim_dir / "waveforms"
    staged_cand = sim_dir / "candidate"
    wave_dir.mkdir(parents=True, exist_ok=True)
    staged_cand.mkdir(parents=True, exist_ok=True)
    for f in cand_rtl_files:
        shutil.copy2(f, staged_cand / f.name)

    fs_list = ",".join([
        "/task/public/rtl/shared/uarch_dff.sv",
        "/task/public/rtl/shared/uarch_dffr.sv",
        *[f"/out/sim/candidate/{f.name}" for f in cand_rtl_files],
        "/task/public/rtl/parent/uarch_stid_wrap_parent.sv",
        "/task/trusted/wrappers/stid_wrap_suite_top.sv",
    ])
    uid_gid = f"{os.getuid()}:{os.getgid()}"
    cname = f"jb_stidsim_{os.getpid()}_{uuid.uuid4().hex[:10]}"

    script = f"""
set -e
WORK=/tmp/stid_wrap_picker
mkdir -p "$WORK"
cd "$WORK"
picker export /task/trusted/wrappers/stid_wrap_suite_top.sv \\
  --fs "{fs_list}" \\
  --sim verilator --rw 1 --sname STIDWrapSuite --tdir "$WORK/" \\
  -j {build_jobs} \\
  -V "-I/task/public/rtl/shared -Wno-DECLFILENAME -Wno-UNUSED -Wno-UNOPTFLAT -O1" \\
  -S "-I/task/public/rtl/shared" \\
  -C "-O1" \\
  -w "$WORK/STIDWrapSuite/stid_wrap.fst" > /out/sim/picker_build.log 2>&1

set +e
rm -f /out/sim/functional_coverage.json /out/sim/perf_report.json
JUDEBENCH_WAVE_DIR=/out/sim/waveforms \\
JUDEBENCH_COV_OUT=/out/sim/functional_coverage.json \\
PYTHONPATH="$WORK:/task/trusted" \\
python3 -m pytest -v --tb=short -o cache_dir=/tmp/pytest_cache \\
  --junitxml=/out/sim/junit.xml \\
  /task/trusted/test_stid_wrap_stages.py > /out/sim/pytest.log 2>&1
pytest_rc=$?

PYTHONPATH="$WORK:/task/trusted" \\
python3 /task/trusted/perf_verification.py --out /out/sim/perf_report.json --wave "$WORK/perf.fst" > /out/sim/perf.log 2>&1
perf_rc=$?

echo "{{\\"pytest_rc\\": $pytest_rc, \\"perf_rc\\": $perf_rc}}" > /out/sim/sim_rc.json
exit 0
"""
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
            "built": False, "passed_tests": [], "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
            "functional_coverage": None, "perf_ok": False, "perf": None,
        }
    finally:
        subprocess.run(_docker_prefix() + ["rm", "-f", cname], capture_output=True)

    if proc.returncode != 0:
        return {
            "built": False, "passed_tests": [], "failed_tests": list(L3_WEIGHTS) + list(L4_WEIGHTS),
            "functional_coverage": None, "perf_ok": False, "perf": None,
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
    spec_clean = re.sub(r"<!--.*?-->", "", spec_txt, flags=re.DOTALL)
    try:
        plan = json.loads(plan_path.read_text())
    except Exception:
        return {"raw_score": 0.0, "gated_score": 0.0, "breakdown": {"invalid_json": True}}

    none_keys = [k for k, v in plan.items() if v is None]
    if "TODO" in spec_txt or len(spec_clean.strip()) < 80 or len(none_keys) >= 3:
        return {
            "raw_score": 0.0,
            "gated_score": 0.0,
            "breakdown": {"unfilled_template": True, "null_keys": none_keys},
        }

    # Unicode escapes below retain legacy planning-keyword compatibility.
    plan_blob = json.dumps(list(plan.values()), ensure_ascii=False).lower()
    hazards_txt = (
        " ".join(str(x) for x in (plan.get("identified_combinational_loop_hazards") or [])).lower()
        + " "
        + spec_txt.lower()
    )
    found_grant_loop = ("st_fire_grant" in hazards_txt) and any(
        k in hazards_txt for k in ("st_alloc_can_accept", "phys_idx", "loop", "scc", "\u7ec4\u5408\u73af", "\u53cd\u9988")
    )
    found_tag_x_hazard = any(
        k in hazards_txt for k in ("raw_tag_flat", "uarch_dff", "unreset", "resetless", "\u65e0\u590d\u4f4d")
    ) and any(k in hazards_txt for k in ("valid", "4-state", "x-safe", "x-isolat", "bx", "\u56db\u6001", "ld_raw_accept"))
    l1_1 = (2.5 if found_grant_loop else 0.0) + (2.5 if found_tag_x_hazard else 0.0)

    all_txt = plan_blob + " " + spec_txt.lower()
    ring_age_ok = any(
        k in all_txt for k in ("wrap", "lap", "stid", "timestamp", "ring", "modulo", "\u6298\u8fd4", "\u5708", "\u73af\u5f62")
    ) and any(k in all_txt for k in ("sb_size", "non-pow", "non_pow", "12", "20", "\u975e2", "\u975e 2", "jump"))
    drain_flush_ok = any(
        k in all_txt for k in ("st_l1d_done", "rmw", "drain", "sweep", "\u843d\u76d8", "\u6e05\u626b")
    ) and any(k in all_txt for k in ("br_flush", "rollback", "reseed", "\u56de\u6eda", "\u51b2\u5237"))
    bypass_ok = any(
        k in all_txt for k in ("st_commit", "bypass", "feedforward", "surviving", "same-cycle", "same_cycle", "\u65c1\u8def", "\u524d\u9988", "\u540c\u62cd")
    )
    clkgate_ok = any(
        k in all_txt for k in ("uarch_dffr", "gating", "per_slot", "per-slot", "write_enable", "\u95e8\u63a7")
    )
    l1_2 = (1.5 if ring_age_ok else 0.0) + (1.25 if drain_flush_ok else 0.0) + (1.25 if bypass_ok else 0.0) + (1.0 if clkgate_ok else 0.0)

    has_mermaid = ("```mermaid" in spec_txt) and (spec_txt.count("-->") >= 2 or spec_txt.count("->") >= 3)
    est_s12 = _extract_first_int(
        plan,
        (
            "estimated_core_flops_s12",
            "estimated_core_flops_sb12",
            "estimated_flops_s12",
            "estimated_flops_sb12",
        ),
    )
    est_s20 = _extract_first_int(
        plan,
        (
            "estimated_core_flops_s20",
            "estimated_core_flops_sb20",
            "estimated_flops_s20",
            "estimated_flops_sb20",
        ),
    )
    act_s12, act_s20 = eda_res["core_s12"]["seq_flops"], eda_res["core_s20"]["seq_flops"]
    ff_match = (
        est_s12 is not None and est_s20 is not None
        and act_s12 > 0 and act_s20 > 0
        and abs(est_s12 - act_s12) / act_s12 <= 0.25 and abs(est_s20 - act_s20) / act_s20 <= 0.25
    )
    cp_txt = (
        str(plan.get("predicted_critical_path") or "")
        + " "
        + str(plan.get("clock_gating_and_power_strategy") or "")
    ).lower()
    cp_ok = len(cp_txt) >= 25 and any(
        k in cp_txt for k in ("agu", "br_flush", "drain", "uarch_dffr", "modulo", "gating", "\u95e8\u63a7", "slot", "arc", "wrap")
    )
    l1_3 = (1.5 if has_mermaid else 0.0) + (2.0 if ff_match else 0.0) + (1.5 if cp_ok else 0.0)

    raw = round(l1_1 + l1_2 + l1_3, 2)
    gated = min(raw, 5.0) if l3_score < 14.0 else raw
    return {
        "raw_score": raw,
        "gated_score": gated,
        "breakdown": {
            "l1_1_comb_loop_and_x_hazards_5": l1_1,
            "l1_2_wrap_rmw_bypass_gating_5": round(l1_2, 2),
            "l1_3_diagram_ff_timing_power_5": l1_3,
            "estimated_vs_actual_flops_s12": [est_s12, act_s12],
            "estimated_vs_actual_flops_s20": [est_s20, act_s20],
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
    ref_area_s20: float | None = None,
    ref_power_s20_uw: float | None = None,
    build_jobs: int = 4,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    if ref_area_s20 is None or ref_power_s20_uw is None:
        g_area, g_pwr = _load_golden_ppa_refs()
        ref_area_s20 = ref_area_s20 or g_area
        ref_power_s20_uw = ref_power_s20_uw or g_pwr
    ref_mixed_ipc = _load_golden_mixed_ipc()

    eda = run_eda_ppa_and_loops(cand_rtl_files, out_dir)
    if eda.get("forbidden_construct"):
        return {
            "name": name,
            "snapshot_score_100": 0.0,
            "error": eda.get("reason", "Forbidden simulation/system construct"),
        }

    sim = run_picker_func_and_perf(cand_rtl_files, out_dir, build_jobs=build_jobs)
    passed_set = set(sim["passed_tests"])
    non_trivial = eda["core_s20"]["mapped_cells"] >= 40 and eda["core_s20"]["seq_flops"] >= 32

    # V2 L2 (15.0 pts): strictly decoupled from Verilator lint warnings (`vlint` scored only in L5.B 1.5 pts)
    if not non_trivial:
        l2_elab, l2_scc, l2_latch_drv, l2_4state = 0.0, 0.0, 0.0, 0.0
    else:
        l2_elab = 3.0 if eda["codes"]["elab_ok"] == 1 else 0.0
        l2_scc = 6.0 if eda["combinational_loop_free"] else 0.0
        l2_latch_drv = 3.0 if eda["zero_latches_and_no_multidriver"] else 0.0
        l2_4state = 3.0 if eda["codes"]["four_state_ok"] == 1 else 0.0
    l2_score = round(l2_elab + l2_scc + l2_latch_drv + l2_4state, 2)

    l3_unlocked = non_trivial and eda["combinational_loop_free"]
    l3_breakdown = {k: (w if (l3_unlocked and k in passed_set) else 0.0) for k, w in L3_WEIGHTS.items()}
    l3_score = round(sum(l3_breakdown.values()), 2)

    l4_unlocked = l3_unlocked and (l3_score >= 14.0)
    l4_raw = {k: (w if (l4_unlocked and k in passed_set) else 0.0) for k, w in L4_WEIGHTS.items()}
    l4_score = round(sum(l4_raw.values()), 2) if l4_unlocked else 0.0

    l1_res = score_l1_planning(spec_path, plan_path, eda, l3_score)
    l1_score = l1_res["gated_score"]

    # Strict Zero-Inversion Gate: L5 unlocks ONLY when L2=15, L3=20, L4=25 (never locked by harmless vlint!)
    l5_unlocked = (l2_score == 15.0) and (l3_score == 20.0) and (l4_score == 25.0)

    p_commit_byp, p_sweep_byp, p_tail_mix, l5a_perf = 0.0, 0.0, 0.0, 0.0
    if l5_unlocked and sim["perf_ok"] and sim["perf"] is not None:
        prf = sim["perf"]
        p_commit_byp = _lin(prf["full_sb_commit_bypass_st_per_cyc"], 1.05, 1.98, 0.0, 3.5)
        p_sweep_byp = _lin(prf["full_raw_sweep_bypass_ld_per_cyc"], 0.81, 0.99, 0.0, 3.5)
        p3_tail = _lin(prf["tail_cross_dual_st_per_cyc"], 1.59, 1.98, 0.0, 1.8)
        p3_mix = _lin(prf["mixed_lsu_ipc_avg"] / ref_mixed_ipc, 0.78, 0.99, 0.0, 1.2)
        p_tail_mix = round(p3_tail + p3_mix, 2)
        l5a_perf = round(p_commit_byp + p_sweep_byp + p_tail_mix, 2)

    cand_area_s20 = eda["core_s20"]["mapped_area"]
    wns_s12 = eda["core_s12"]["wns_ns"]
    wns_s20 = eda["core_s20"]["wns_ns"]
    cand_pwr_s20_uw = eda["core_s20"]["power_uw"]

    l5b_area, l5b_timing, l5b_sta_pwr, l5b_clkgate, l5b_compact, l5b_pwr_tot, l5b_lint, l5b_ppa = (
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    )
    if l5_unlocked and cand_area_s20 is not None and wns_s12 is not None and cand_pwr_s20_uw is not None:
        l5b_area = _lin(cand_area_s20 / ref_area_s20, 1.03, 3.20, 4.5, 0.5)

        t_s12 = 2.25 if wns_s12 >= 0.0 else _lin(wns_s12, -0.45, 0.0, 0.0, 1.85)
        t_s20 = 2.25 if (wns_s20 is not None and wns_s20 >= 0.0) else (
            _lin(wns_s20, -0.55, 0.0, 0.0, 1.90) if wns_s20 is not None else 0.0
        )
        l5b_timing = round(t_s12 + t_s20, 2)

        l5b_sta_pwr = _lin(cand_pwr_s20_uw / ref_power_s20_uw, 1.03, 3.40, 2.5, 0.3)
        l5b_clkgate = 1.0 if eda["per_slot_clkgate"] else 0.0
        l5b_compact = 1.0 if eda["compact_seq_flops"] else 0.0
        l5b_pwr_tot = round(l5b_sta_pwr + l5b_clkgate + l5b_compact, 2)

        if eda["codes"]["vlint_rc"] == 0 and eda["codes"].get("vlint_warnings", 0) == 0:
            l5b_lint = 1.5
        elif eda["codes"].get("vlint_warnings", 99) <= 3:
            l5b_lint = 0.75
        else:
            l5b_lint = 0.0
        l5b_ppa = round(l5b_area + l5b_timing + l5b_pwr_tot + l5b_lint, 2)

    l5_score = round(l5a_perf + l5b_ppa, 2)
    total = round(l1_score + l2_score + l3_score + l4_score + l5_score, 2)

    fmax_s20 = eda["core_s20"]["fmax_ghz"] or 0.0
    m_ipc = sim["perf"]["mixed_lsu_ipc_avg"] if sim["perf"] else 0.0
    eff_gops = round(m_ipc * min(fmax_s20, 1.30), 4)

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
                "scc_loop_free_6": l2_scc,
                "zero_latches_and_no_multidriver_3": l2_latch_drv,
                "four_state_x_and_async_reset_3": l2_4state,
                "four_state_diag": eda["codes"].get("four_state_diag"),
                "vlint_decoupled_from_l2": True,
                "vlint_rc": eda["codes"]["vlint_rc"],
                "vlint_warnings": eda["codes"].get("vlint_warnings", 0),
                "elab_diagnostic": eda["elab_diagnostic"],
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
                    "full_sb_commit_bypass_3p5": p_commit_byp,
                    "full_raw_sweep_bypass_3p5": p_sweep_byp,
                    "tail_cross_and_mixed_ipc_3p0": p_tail_mix,
                    "metrics": {
                        "full_sb_commit_bypass_st_per_cyc": sim["perf"]["full_sb_commit_bypass_st_per_cyc"] if sim["perf"] else None,
                        "full_raw_sweep_bypass_ld_per_cyc": sim["perf"]["full_raw_sweep_bypass_ld_per_cyc"] if sim["perf"] else None,
                        "tail_cross_dual_st_per_cyc": sim["perf"]["tail_cross_dual_st_per_cyc"] if sim["perf"] else None,
                        "mixed_lsu_ipc_avg": sim["perf"]["mixed_lsu_ipc_avg"] if sim["perf"] else None,
                        "joint_effective_gops": eff_gops,
                    },
                },
                "L5B_physical_ppa_15": {
                    "score_15": l5b_ppa,
                    "area_s20_4p5": l5b_area,
                    "timing_s12_s20_4p5": l5b_timing,
                    "power_clkgate_compact_4p5": l5b_pwr_tot,
                    "opensta_power_uw_2p5": l5b_sta_pwr,
                    "per_slot_clkgate_1p0": l5b_clkgate,
                    "compact_seq_flops_le230_1p0": l5b_compact,
                    "clean_lint_1p5": l5b_lint,
                    "power_unit": "uW",
                    "power_model": POWER_MODEL_TAG,
                    "dff_instances_s12": eda["dff_instances_s12"],
                    "dffr_instances_s12": eda["dffr_instances_s12"],
                    "dff_instances_s20": eda["dff_instances_s20"],
                    "dffr_instances_s20": eda["dffr_instances_s20"],
                    "per_slot_clkgate": eda["per_slot_clkgate"],
                    "compact_seq_flops": eda["compact_seq_flops"],
                    "core_s12": eda["core_s12"],
                    "core_s20": eda["core_s20"],
                },
            },
        },
    }
    (out_dir / "process_score.json").write_text(json.dumps(rep, indent=2) + "\n")
    return rep


def calibrate_all(out_root: Path | None = None) -> dict:
    res_root = (out_root or (TRUSTED_DIR / "verification_results")).resolve()
    res_root.mkdir(parents=True, exist_ok=True)
    ref_area_s20, ref_power_s20_uw = _load_golden_ppa_refs()
    targets = [
        ("golden_uarch_dual_wrap", TRUSTED_DIR / "reference_solutions/golden_uarch_dual_wrap"),
        ("alt_3bit_slot_array", TRUSTED_DIR / "reference_solutions/alt_3bit_slot_array"),
        ("mut_coarse_clkgate", TRUSTED_DIR / "mutants/mut_coarse_clkgate"),
        ("mut_perf_no_commit_bypass", TRUSTED_DIR / "mutants/mut_perf_no_commit_bypass"),
        ("mut_perf_no_sweep_bypass", TRUSTED_DIR / "mutants/mut_perf_no_sweep_bypass"),
        ("mut_perf_tail_single_step", TRUSTED_DIR / "mutants/mut_perf_tail_single_step"),
        ("mut_bloat_32b_ts_modulo", TRUSTED_DIR / "mutants/mut_bloat_32b_ts_modulo"),
        ("mut_xprop_raw_tag", TRUSTED_DIR / "mutants/mut_xprop_raw_tag"),
        ("mut_1bit_wrap_alias_bug", TRUSTED_DIR / "mutants/mut_1bit_wrap_alias_bug"),
        ("mut_flush_kill_survivor", TRUSTED_DIR / "mutants/mut_flush_kill_survivor"),
        ("mut_concurrent_sweep_drop", TRUSTED_DIR / "mutants/mut_concurrent_sweep_drop"),
        ("mut_wrap_miss_jump_one", TRUSTED_DIR / "mutants/mut_wrap_miss_jump_one"),
        ("mut_naive_unsigned_cmp", TRUSTED_DIR / "mutants/mut_naive_unsigned_cmp"),
        ("mut_defensive_grant_loop", TRUSTED_DIR / "mutants/mut_defensive_grant_loop"),
    ]
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {
            pool.submit(
                evaluate_snapshot,
                name,
                [d / "uarch_stid_wrap_core.sv"],
                d / "candidate_spec.md",
                d / "arch_plan.json",
                res_root / name,
                ref_area_s20=ref_area_s20,
                ref_power_s20_uw=ref_power_s20_uw,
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
                "four_state_category": rep["details"]["L2"]["four_state_diag"]["failure_category"],
                "func_cov_pct": fc["coverage_pct"] if fc else None,
                "L5A_perf_10": l5a["score_10"],
                "L5B_ppa_15": l5b["score_15"],
                "perf_metrics": l5a["metrics"],
                "dff_instances_s20": l5b["dff_instances_s20"],
                "dffr_instances_s20": l5b["dffr_instances_s20"],
                "seq_flops_s12": l5b["core_s12"]["seq_flops"],
                "seq_flops_s20": l5b["core_s20"]["seq_flops"],
                "area_s20_um2": l5b["core_s20"]["mapped_area"],
                "power_s20_uw": l5b["core_s20"]["power_uw"],
                "wns_s12_ns": l5b["core_s12"]["wns_ns"],
                "wns_s20_ns": l5b["core_s20"]["wns_ns"],
            }
            print(
                f"[{name:30s}] Score={rep['snapshot_score_100']:6.2f} | "
                f"Layers={list(rep['layer_scores'].values())} | "
                f"L5A={l5a['score_10']:5.2f}/10 L5B={l5b['score_15']:5.2f}/15 | "
                f"WNS=({l5b['core_s12']['wns_ns']}, {l5b['core_s20']['wns_ns']})",
                flush=True,
            )

    sorted_names = sorted(results, key=lambda k: results[k]["score_100"], reverse=True)
    summary = {
        "calibrated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "task_version": "task-easy-01-ring-id-wrap-v2",
        "reference_ppa_s20": {"area_um2": ref_area_s20, "power_uw": ref_power_s20_uw},
        "samples": {name: results[name] for name in sorted_names},
    }
    (res_root / "calibration_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibrate-all", action="store_true")
    parser.add_argument("--candidate-dir", type=Path)
    parser.add_argument("--name", default="candidate")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.calibrate_all:
        calibrate_all(args.output_dir)
        return
    if args.candidate_dir is None:
        raise SystemExit("Pass --candidate-dir <path> or --calibrate-all")
    cdir = args.candidate_dir.resolve()
    out = (args.output_dir or (TRUSTED_DIR / "verification_results" / args.name)).resolve()
    svs = sorted(cdir.glob("*.sv")) or sorted((cdir / "rtl/candidate").glob("*.sv"))
    print(json.dumps(evaluate_snapshot(args.name, svs, cdir / "candidate_spec.md", cdir / "arch_plan.json", out), indent=2))


if __name__ == "__main__":
    main()
