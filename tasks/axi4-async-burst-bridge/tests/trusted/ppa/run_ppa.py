"""Stage `ppa`: post-synthesis SKY130HD area/STA/power + workload completion cycles.

Strictly enforces `<= 3` CPU cores across Verilator build, Yosys synthesis, and OpenROAD STA.
Only executes when all hard gates and all functional clauses have passed 100% (unless
`--standalone` is supplied for maintainer calibration).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

_TRUSTED = Path(__file__).resolve().parents[1]
if str(_TRUSTED) not in sys.path:
    sys.path.insert(0, str(_TRUSTED))

from common.eda import build_eda_env, find_eda_tool, run_pgroup  # noqa: E402
from common.filelist import SubmissionBoundaryError, load_validated_filelist  # noqa: E402
from common.report_io import all_functional_passed, verifier_logs_dir, work_dir, write_stage_report  # noqa: E402

STAGE = "ppa"
PPA_DIR = Path(__file__).resolve().parent
SIMV_FW = _TRUSTED / "sim_verilator/framework"
MAX_CORES = 3
DEFAULT_PARAMS: dict[str, int] = {'ADDR_W': 24, 'DATA_W': 32, 'ID_W': 3, 'FIFO_DEPTH': 8}


def _discover_sky130_pdk() -> tuple[Path, Path, Path]:
    """Locate SKY130HD tt_025C_1v80 Liberty, tech LEF, and cell LEF across container & host."""
    env_lib = os.environ.get("SKY130_HD_LIBERTY")
    env_tlef = os.environ.get("SKY130_HD_TLEF")
    env_clef = os.environ.get("SKY130_HD_CLEF")
    if env_lib and env_tlef and env_clef:
        p_lib, p_tl, p_cl = Path(env_lib), Path(env_tlef), Path(env_clef)
        if p_lib.is_file() and p_tl.is_file() and p_cl.is_file():
            return p_lib, p_tl, p_cl

    orfs_hd = Path("/opt/orfs/flow/platforms/sky130hd")
    if (
        (orfs_hd / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib").is_file()
        and (orfs_hd / "lef/sky130_fd_sc_hd.tlef").is_file()
        and (orfs_hd / "lef/sky130_fd_sc_hd_merged.lef").is_file()
    ):
        return (
            orfs_hd / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib",
            orfs_hd / "lef/sky130_fd_sc_hd.tlef",
            orfs_hd / "lef/sky130_fd_sc_hd_merged.lef",
        )

    roots: list[Path] = []
    if os.environ.get("PDK_ROOT", "").strip():
        roots.append(Path(os.environ["PDK_ROOT"].strip()))
    roots += [
        Path("/opt/pdks/sky130A/libs.ref/sky130_fd_sc_hd"),
        Path("/opt/pdks/volare/sky130/versions"),
        Path("/opt/pdks/skywater-pdk/libraries/sky130_fd_sc_hd/latest"),
    ]
    for r in roots:
        lib = r / "lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
        tlef = r / "techlef/sky130_fd_sc_hd__nom.tlef"
        clef = r / "lef/sky130_fd_sc_hd.lef"
        if lib.is_file() and tlef.is_file() and clef.is_file():
            return lib, tlef, clef
        if r.is_dir():
            libs = sorted(r.rglob("sky130_fd_sc_hd__tt_025C_1v80.lib"))
            tlefs = sorted(r.rglob("sky130_fd_sc_hd__nom.tlef"))
            clefs = sorted(r.rglob("sky130_fd_sc_hd.lef"))
            if libs and tlefs and clefs:
                return libs[0], tlefs[0], clefs[0]
    raise FileNotFoundError("cannot locate SKY130HD tt_025C_1v80.lib / nom.tlef / .lef")


def _nand2_area(liberty_path: Path) -> float:
    txt = liberty_path.read_text(encoding="utf-8", errors="replace")
    cell = re.search(r'cell\s*\(\s*"?sky130_fd_sc_hd__nand2_1"?\s*\)\s*\{(.*?)(?=\n\s*cell\s*\(|\Z)', txt, re.S)
    m = re.search(r"\barea\s*:\s*([0-9.eE+-]+)\s*;", cell.group(1)) if cell else None
    if not m or float(m.group(1)) <= 0:
        raise RuntimeError("cannot parse sky130_fd_sc_hd__nand2_1 area from Liberty")
    return float(m.group(1))


def _cfg_params(cfg: dict[str, Any]) -> dict[str, int]:
    merged = dict(DEFAULT_PARAMS)
    if isinstance(cfg.get("parameters"), dict):
        for k, v in cfg["parameters"].items():
            merged[str(k)] = int(v)
    return merged


def _run_perf_bench(sub, tmp_dir: Path, cfg: dict[str, Any], jobs: int) -> tuple[bool, dict[str, Any], str]:
    verilator = find_eda_tool("verilator")
    mdir = tmp_dir / "perf_obj"
    mdir.mkdir(parents=True, exist_ok=True)
    main_cpp = PPA_DIR / "ppa_perf_main.cpp"
    if not main_cpp.is_file():
        return False, {}, f"missing perf workload driver: {main_cpp}"
    params = _cfg_params(cfg)
    defs = " ".join(f"-DP_{k}={v}" for k, v in params.items())
    gparams = [f"-G{k}={v}" for k, v in params.items()]
    argv = [
        str(verilator), "--cc", "--exe", "--build", "-j", str(jobs),
        "--no-timing", "--timescale-override", "1ps/1ps",
        "-Wno-fatal", "-Wno-lint", "-Wno-style",
        "--top-module", cfg["top_module"], "--prefix", "Vdut",
        "-Mdir", str(mdir), "-o", "sim_ppa_perf",
        *gparams,
        "-CFLAGS", f"-std=c++17 -O2 {defs} -I{SIMV_FW}",
        "-MAKEFLAGS", "OPT_FAST=-O2",
        *[f"-I{d}" for d in sub.include_dirs],
        *[str(s) for s in sub.source_files],
        str(main_cpp),
    ]
    t0 = time.monotonic()
    b_res = run_pgroup(argv, cwd=mdir, timeout_sec=cfg["perf_sim_timeout_sec"])
    build_sec = round(time.monotonic() - t0, 2)
    exe = mdir / "sim_ppa_perf"
    if b_res.timed_out or b_res.returncode != 0 or not exe.is_file():
        return False, {"build_sec": build_sec}, f"perf Verilator build failed: {(b_res.stderr or b_res.stdout)[-1200:]}"

    out_json = tmp_dir / "perf_result.json"
    t1 = time.monotonic()
    r_res = run_pgroup([str(exe), "--out", str(out_json)], cwd=tmp_dir, timeout_sec=cfg["perf_sim_timeout_sec"])
    run_sec = round(time.monotonic() - t1, 3)
    if r_res.timed_out or r_res.returncode != 0 or not out_json.is_file():
        return False, {"build_sec": build_sec, "run_sec": run_sec}, (
            f"perf workload failed (rc={r_res.returncode}, timed_out={r_res.timed_out})"
        )
    doc = json.loads(out_json.read_text(encoding="utf-8"))
    doc["build_sec"] = build_sec
    doc["run_sec"] = run_sec
    if not doc.get("ok") or float(doc.get("perf_cycles", 0.0)) <= 0.0:
        return False, doc, f"perf workload error: {doc.get('error', 'invalid perf_cycles')}"
    return True, doc, "ok"


def _run_sky130_ppa(sub, tmp_dir: Path, logs: Path, cfg: dict[str, Any], threads: int) -> tuple[bool, dict[str, Any], str]:
    yosys = find_eda_tool("yosys")
    openroad_hit = shutil.which("openroad", path=build_eda_env().get("PATH"))
    if not openroad_hit:
        raise FileNotFoundError("openroad not found in PATH")
    lib, tlef, clef = _discover_sky130_pdk()

    net_v = tmp_dir / "synth_sky130.v"
    ys_file = tmp_dir / "synth_sky130.ys"
    incs = " ".join(f'-I"{d}"' for d in sub.include_dirs)
    files = " ".join(f'"{f}"' for f in sub.source_files)
    params = _cfg_params(cfg)
    chparam_lines = [f"chparam -set {k} {v} {cfg['top_module']}" for k, v in params.items()]
    ys_file.write_text(
        "\n".join([
            f"read_verilog -sv -defer {incs} {files}",
            *chparam_lines,
            f"hierarchy -check -top {cfg['top_module']}",
            f"synth -top {cfg['top_module']} -flatten",
            f'dfflibmap -liberty "{lib}"',
            f'abc -liberty "{lib}" -D {int(cfg["abc_target_ps"])}',
            "hilomap -hicell sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO",
            "insbuf -buf sky130_fd_sc_hd__buf_2 A X",
            "opt_clean -purge",
            f'write_verilog -noattr -noexpr -nohex -nodec "{net_v}"',
            "",
        ]),
        encoding="utf-8",
    )
    t0 = time.monotonic()
    y_res = run_pgroup([str(yosys), "-q", "-s", str(ys_file)], cwd=tmp_dir, timeout_sec=cfg["synth_timeout_sec"])
    synth_sec = round(time.monotonic() - t0, 2)
    (logs / "ppa_yosys.log").write_text(y_res.stdout + y_res.stderr, encoding="utf-8")
    if y_res.timed_out or y_res.returncode != 0 or not net_v.is_file():
        return False, {"synth_sec": synth_sec}, f"Yosys SKY130HD synthesis failed (rc={y_res.returncode})"

    mapped_txt = net_v.read_text(encoding="utf-8", errors="replace")
    net_v.write_text(re.sub(r"\b(input|output|wire)\s+signed\b", r"\1", mapped_txt), encoding="utf-8")

    param_env = {f"PPA_{k}": str(v) for k, v in params.items()}
    or_env = {
        **build_eda_env(),
        **param_env,
        "PPA_THREADS": str(threads),
        "SKY130_HD_LIBERTY": str(lib),
        "SKY130_HD_TLEF": str(tlef),
        "SKY130_HD_CLEF": str(clef),
        "PPA_NETLIST_V": str(net_v),
        "PPA_TOP": cfg["top_module"],
        "PPA_SDC": str(PPA_DIR / "constraints.sdc"),
        "PPA_WORK": str(tmp_dir),
        "PPA_CLOCK_PERIOD_NS": str(cfg["clock_period_ns"]),
        "PPA_CLOCK_UNCERTAINTY_NS": str(cfg["clock_uncertainty_ns"]),
        "PPA_INPUT_DELAY_NS": str(cfg["input_delay_ns"]),
        "PPA_OUTPUT_DELAY_NS": str(cfg["output_delay_ns"]),
        "PPA_OUTPUT_LOAD_PF": str(cfg["output_load_pf"]),
        "PPA_DRIVING_CELL": str(cfg["driving_cell"]),
        "PPA_SIGNAL_ACTIVITY": str(cfg["signal_activity_per_cycle"]),
        "PPA_SIGNAL_DUTY": str(cfg["signal_high_probability"]),
    }
    t1 = time.monotonic()
    o_res = run_pgroup(
        [openroad_hit, "-no_init", "-no_splash", "-exit", str(PPA_DIR / "measure_openroad.tcl")],
        cwd=tmp_dir,
        env=or_env,
        timeout_sec=cfg["sta_timeout_sec"],
    )
    sta_sec = round(time.monotonic() - t1, 2)
    log_txt = o_res.stdout + o_res.stderr
    (logs / "ppa_openroad.log").write_text(log_txt, encoding="utf-8")
    if o_res.timed_out or o_res.returncode != 0 or re.search(r"\[ERROR|^Error:", log_txt, re.M):
        raise RuntimeError(f"OpenROAD STA failed (rc={o_res.returncode}, timed_out={o_res.timed_out})")

    chk_rpt = (tmp_dir / "constraints-check.rpt").read_text(encoding="utf-8", errors="replace")
    (logs / "ppa_constraints_check.rpt").write_text(chk_rpt, encoding="utf-8")
    if re.search(r"unclocked register/latch pins|no clock", chk_rpt, re.I):
        return False, {"synth_sec": synth_sec, "sta_sec": sta_sec}, "unclocked sequential pins in synthesized netlist"

    area_doc = json.loads((tmp_dir / "area.json").read_text(encoding="utf-8"))
    sm = re.search(r"worst slack max\s+([0-9.eE+-]+)", log_txt)
    hm = re.search(r"worst slack min\s+([0-9.eE+-]+)", log_txt)
    pm = re.search(r"^Total\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", log_txt, re.M)
    dm = re.search(r"PPA_DRV slew (\d+) capacitance (\d+) fanout (\d+)", log_txt)
    if not sm or not hm or not pm:
        raise RuntimeError("missing slack or power lines in OpenROAD report")

    setup_slack = float(sm.group(1))
    hold_slack = float(hm.group(1))
    p_vals = [float(x) for x in pm.groups()]
    drv = (
        {"max_slew": int(dm.group(1)), "max_capacitance": int(dm.group(2)), "max_fanout": int(dm.group(3))}
        if dm else {}
    )
    area_um2 = float(area_doc["area_um2"])
    nand2_um2 = _nand2_area(lib)
    eq_gates = area_um2 / nand2_um2
    period_ns = float(cfg["clock_period_ns"])
    eff_period_ns = max(float(cfg["min_effective_period_ns"]), period_ns - setup_slack)

    metrics = {
        "area_um2": round(area_um2, 4),
        "logical_instances": int(area_doc["logical_instances"]),
        "nand2_area_um2": round(nand2_um2, 6),
        "equivalent_nand2_gates": round(eq_gates, 2),
        "clock_period_ns": period_ns,
        "setup_slack_ns": round(setup_slack, 6),
        "hold_slack_ns": round(hold_slack, 6),
        "effective_period_ns": round(eff_period_ns, 6),
        "power_w": p_vals[3],
        "power_components_w": {"internal": p_vals[0], "switching": p_vals[1], "leakage": p_vals[2]},
        "design_rule_violations": drv,
        "synth_sec": synth_sec,
        "sta_sec": sta_sec,
        "flow_revision": cfg["revision"],
    }
    if not (math.isfinite(area_um2) and area_um2 > 0 and math.isfinite(p_vals[3]) and p_vals[3] > 0):
        raise RuntimeError("non-positive or non-finite area/power values")
    if setup_slack < 0.0:
        return False, metrics, f"setup timing violated: slack={setup_slack:.4f}ns at {period_ns}ns clock"
    if hold_slack < 0.0:
        return False, metrics, f"hold timing violated: slack={hold_slack:.4f}ns"
    if eq_gates > float(cfg["area_max_equivalent_gates"]):
        return False, metrics, f"area {eq_gates:.0f} gates exceeds limit {cfg['area_max_equivalent_gates']}"
    return True, metrics, "ok"


def run_stage(work: Path, logs: Path, standalone: bool, jobs: int) -> int:
    if not standalone:
        ok, why = all_functional_passed(logs)
        if not ok:
            write_stage_report(logs, stage=STAGE, status="skip", reason=f"PPA gated: {why}")
            return 0

    try:
        sub = load_validated_filelist(work)
    except (SubmissionBoundaryError, OSError, UnicodeDecodeError) as exc:
        write_stage_report(logs, stage=STAGE, status="fail", reason=f"invalid submission: {exc}")
        return 0

    cfg = json.loads((PPA_DIR / "config.json").read_text(encoding="utf-8"))
    capped_jobs = min(MAX_CORES, max(1, int(cfg.get("max_threads", MAX_CORES))), jobs)

    tmp_dir = Path(tempfile.mkdtemp(prefix="async-bench-ppa-"))
    try:
        p_ok, perf_doc, p_why = _run_perf_bench(sub, tmp_dir, cfg, capped_jobs)
        if not p_ok:
            write_stage_report(logs, stage=STAGE, status="fail", reason=p_why, metrics={"perf": perf_doc})
            return 0

        s_ok, sta_metrics, s_why = _run_sky130_ppa(sub, tmp_dir, logs, cfg, capped_jobs)
        perf_cycles = float(perf_doc["perf_cycles"])
        eff_ns = float(sta_metrics.get("effective_period_ns", cfg["clock_period_ns"]))
        perf_time_ns = round(eff_ns * perf_cycles, 4)
        extra_perf = {
            f"perf_{k}": v
            for k, v in perf_doc.items()
            if k not in ("ok", "error", "perf_cycles", "build_sec", "run_sec")
        }
        metrics = {
            **sta_metrics,
            **extra_perf,
            "perf_cycles": perf_cycles,
            "perf_time_ns": perf_time_ns,
            "perf_sim_sec": perf_doc["run_sec"],
            "workload_revision": cfg["workload_revision"],
        }
        status = "pass" if s_ok else "fail"
        reason = (
            f"area={metrics['area_um2']:.1f}um2, T_eff={eff_ns:.3f}ns * {perf_cycles:.1f}cyc = {perf_time_ns:.1f}ns, "
            f"power={metrics['power_w']*1e3:.3f}mW"
            if s_ok else s_why
        )
        write_stage_report(logs, stage=STAGE, status=status, reason=reason, metrics=metrics)
        print(f"[{STAGE}] {status}: {reason}")
        return 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--logs-dir", type=Path, default=None)
    ap.add_argument("--standalone", action="store_true", help="run PPA directly without checking prior stage JSONs")
    ap.add_argument("--jobs", type=int, default=MAX_CORES, help="max threads/jobs (hard-capped at 3)")
    args = ap.parse_args(argv)

    logs = (args.logs_dir or verifier_logs_dir()).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    wdir = (args.work_dir or work_dir()).resolve()
    jobs = min(MAX_CORES, max(1, int(os.environ.get("PCS_JOBS", str(args.jobs)))))
    try:
        return run_stage(wdir, logs, args.standalone, jobs)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        write_stage_report(logs, stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
