#!/usr/bin/env python3
"""Stage `sim_xz`: 4-state `iverilog -g2012` async reset, mid-packet recovery, and skewed QDI hazard checks."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_TRUSTED = Path(__file__).resolve().parents[1]
if str(_TRUSTED) not in sys.path:
    sys.path.insert(0, str(_TRUSTED))

from common.eda import CmdResult, find_eda_tool, run_pgroup  # noqa: E402
from common.filelist import SubmissionBoundaryError, load_validated_filelist  # noqa: E402
from common.report_io import (  # noqa: E402
    hard_gates_passed,
    make_point,
    verifier_logs_dir,
    work_dir,
    write_stage_report,
)

STAGE = "sim_xz"
HERE = Path(__file__).resolve().parent
HARNESS_SV = HERE / "lib" / "xz_harness.sv"
JITTER_LIB_SV = HERE / "lib" / "jitter_latch_cells.sv"
COMPILE_TIMEOUT_SEC = 90.0
RUN_TIMEOUT_SEC = 45.0
LOG_CAP_BYTES = 256 * 1024

# Mapping of Yosys simplemap latch cells to `qdi_jitter_dlatch` parameterizations
LATCH_PARAM_SPECS: dict[str, dict[str, int]] = {
    "$_DLATCH_P_":    {"EN_HI": 1, "HAS_R": 0, "R_HI": 1, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_N_":    {"EN_HI": 0, "HAS_R": 0, "R_HI": 1, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_PP0_":  {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_PN0_":  {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_NP0_":  {"EN_HI": 0, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_NN0_":  {"EN_HI": 0, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_PP1_":  {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 1, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_PN1_":  {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 1, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_NP1_":  {"EN_HI": 0, "HAS_R": 1, "R_HI": 1, "R_VAL": 1, "HAS_S": 0, "S_HI": 1},
    "$_DLATCH_NN1_":  {"EN_HI": 0, "HAS_R": 1, "R_HI": 0, "R_VAL": 1, "HAS_S": 0, "S_HI": 1},
    "$_DLATCHSR_PPP_": {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_DLATCHSR_PNP_": {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
    "$_DLATCHSR_PPN_": {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_DLATCHSR_PNN_": {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
    "$_DLATCHSR_NPP_": {"EN_HI": 0, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_DLATCHSR_NNP_": {"EN_HI": 0, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
    "$_DLATCHSR_NPN_": {"EN_HI": 0, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_DLATCHSR_NNN_": {"EN_HI": 0, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
    "$_SR_PP_":        {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_SR_PN_":        {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 1},
    "$_SR_NP_":        {"EN_HI": 1, "HAS_R": 1, "R_HI": 1, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
    "$_SR_NN_":        {"EN_HI": 1, "HAS_R": 1, "R_HI": 0, "R_VAL": 0, "HAS_S": 1, "S_HI": 0},
}


@dataclass(frozen=True)
class SimCase:
    tag: str
    file_name: str
    top: str
    points: tuple[tuple[str, str], ...]
    jitter_netlist: bool = False
    plusargs: tuple[str, ...] = ()


CASES: tuple[SimCase, ...] = (
    SimCase(
        "xz_01_reset",
        "case_xz_01_poweron_and_active_reset.sv",
        "case_xz_01_poweron_and_active_reset",
        (("XZ-T02", "T02"),),
    ),
    SimCase(
        "xz_02_recovery",
        "case_xz_02_midpacket_reset_flush_recovery.sv",
        "case_xz_02_midpacket_reset_flush_recovery",
        (("XZ-T03", "T03"),),
    ),
    SimCase(
        "xz_03_skew",
        "case_xz_03_skewed_dualrail_hazards.sv",
        "case_xz_03_skewed_dualrail_hazards",
        (("XZ-T01-SKEW", "T01"),),
        plusargs=("+POINT_ID=XZ-T01-SKEW",),
    ),
    SimCase(
        "xz_04_latch_jitter",
        "case_xz_03_skewed_dualrail_hazards.sv",
        "case_xz_03_skewed_dualrail_hazards",
        (("XZ-T01-LATCH-JITTER", "T01"),),
        jitter_netlist=True,
        plusargs=("+POINT_ID=XZ-T01-LATCH-JITTER",),
    ),
)


def _all_expected() -> list[tuple[str, str]]:
    return [pt for case in CASES for pt in case.points]


def _resolve_iverilog() -> tuple[Path, Path]:
    return find_eda_tool("iverilog"), find_eda_tool("vvp")


def _clip(text: str, limit: int = 600) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _write_log(logs_dir: Path, name: str, res: CmdResult) -> None:
    out = logs_dir / STAGE
    out.mkdir(parents=True, exist_ok=True)
    body = (
        f"$ {' '.join(res.argv)}\n"
        f"# returncode={res.returncode} timed_out={res.timed_out}\n"
        f"----- stdout -----\n{res.stdout}\n----- stderr -----\n{res.stderr}\n"
    )
    data = body.encode("utf-8", errors="replace")
    if len(data) > LOG_CAP_BYTES:
        data = data[:LOG_CAP_BYTES] + b"\n[truncated]\n"
    (out / name).write_bytes(data)


def parse_points(stdout: str) -> dict[str, list[tuple[str, str, str]]]:
    found: dict[str, list[tuple[str, str, str]]] = {}
    for line in stdout.splitlines():
        if not line.startswith("POINT|"):
            continue
        parts = line.rstrip("\r").split("|", 4)
        if len(parts) < 4:
            continue
        _, pid, feat, result = parts[:4]
        detail = parts[4] if len(parts) == 5 else ""
        found.setdefault(pid.strip(), []).append((feat.strip(), result.strip(), detail.strip()))
    return found


def _build_jitter_dut(sources: tuple[Path, ...], include_dirs: tuple[Path, ...], tmp_dir: Path) -> tuple[bool, Path, str]:
    yosys = find_eda_tool("yosys")
    incs = " ".join(f'-I"{d}"' for d in include_dirs)
    files = " ".join(f'"{f}"' for f in sources)
    raw_json = tmp_dir / "jitter_raw.json"
    mod_json = tmp_dir / "jitter_mod.json"
    dut_v = tmp_dir / "jitter_dut.sv"
    ys = "\n".join([
        f"read_verilog -sv -nomem2reg {incs} {files}",
        "hierarchy -check -top qdi_wormhole_switch_4x4 -chparam DATA_W 8 -chparam PORT_EN_MASK 4'b1111",
        "proc",
        "opt_clean",
        "setattr -mod -unset keep_hierarchy *",
        "flatten",
        "opt_clean",
        "simplemap t:$dlatch* t:$adlatch* t:$dlatchsr* t:$sr*",
        "opt_clean",
        f'write_json "{raw_json}"',
        "",
    ])
    (tmp_dir / "jitter_prep.ys").write_text(ys, encoding="utf-8")
    res = run_pgroup(
        [str(yosys), "-q", "-w", "found logic loop", "-s", str(tmp_dir / "jitter_prep.ys")],
        cwd=tmp_dir, timeout_sec=COMPILE_TIMEOUT_SEC,
    )
    if res.timed_out or res.returncode != 0 or not raw_json.is_file():
        return False, dut_v, f"yosys jitter prep failed: {_clip(res.stderr or res.stdout)}"

    doc = json.loads(raw_json.read_text(encoding="utf-8"))
    mod = doc["modules"]["qdi_wormhole_switch_4x4"]
    PRIMES = (3, 5, 7, 11, 13, 17, 19, 23)
    idx = 0
    for cname in sorted(mod.get("cells", {})):
        c = mod["cells"][cname]
        spec = LATCH_PARAM_SPECS.get(c.get("type", ""))
        if spec is None:
            continue
        dly = PRIMES[idx % len(PRIMES)]
        idx += 1
        c["type"] = "qdi_jitter_dlatch"
        c["parameters"] = {
            "DLY": f"{dly:032b}",
            **{k: ("1" if v else "0") for k, v in spec.items()},
        }
        conns = c["connections"]
        pdirs = c["port_directions"]
        for pin in ("E", "R", "S", "D"):
            if pin not in conns:
                conns[pin] = ["0"]
                pdirs[pin] = "input"

    mod_json.write_text(json.dumps(doc), encoding="utf-8")
    res2 = run_pgroup(
        [str(yosys), "-q", "-p", f'read_json "{mod_json}"; write_verilog -sv -noattr "{dut_v}"'],
        cwd=tmp_dir, timeout_sec=COMPILE_TIMEOUT_SEC,
    )
    if res2.timed_out or res2.returncode != 0 or not dut_v.is_file():
        return False, dut_v, f"yosys jitter write_verilog failed: {_clip(res2.stderr or res2.stdout)}"
    # Prepend 1ps/1ps timescale so `#(DLY)` delays match harness timescale
    dut_v.write_text("`timescale 1ps/1ps\n" + dut_v.read_text(encoding="utf-8"), encoding="utf-8")
    return True, dut_v, "ok"


def _fail_points(case: SimCase, why: str) -> list[dict[str, Any]]:
    return [make_point(pid, feat, "fail", why) for pid, feat in case.points]


def run_case(
    case: SimCase,
    sources: tuple[Path, ...],
    include_dirs: tuple[Path, ...],
    iverilog: Path,
    vvp: Path,
    logs_dir: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    tb = HERE / case.file_name
    metric: dict[str, Any] = {"case": case.tag}
    with tempfile.TemporaryDirectory(prefix="async-bench-sim-xz-") as tmp:
        tmp_dir = Path(tmp)
        sim_bin = tmp_dir / "sim.vvp"
        argv = [str(iverilog), "-g2012", "-o", str(sim_bin), "-s", case.top]
        if case.jitter_netlist:
            ok, jitter_dut, why = _build_jitter_dut(sources, include_dirs, tmp_dir)
            if not ok:
                return _fail_points(case, why), metric
            argv += ["-DQDI_JITTER_NETLIST", str(JITTER_LIB_SV), str(HARNESS_SV), str(tb), str(jitter_dut)]
        else:
            for inc in include_dirs:
                argv.append(f"-I{inc}")
            argv += [str(HARNESS_SV), str(tb)]
            argv += [str(p) for p in sources]

        t0 = time.monotonic()
        comp = run_pgroup(argv, cwd=tmp_dir, timeout_sec=COMPILE_TIMEOUT_SEC)
        metric["compile_sec"] = round(time.monotonic() - t0, 3)
        metric["compile_rc"] = comp.returncode
        _write_log(logs_dir, f"{case.tag}.compile.log", comp)
        if comp.timed_out:
            return _fail_points(case, "iverilog compile timed out"), metric
        if comp.returncode != 0 or not sim_bin.is_file():
            return _fail_points(case, f"iverilog compile failed: {_clip(comp.stderr or comp.stdout)}"), metric

        t0 = time.monotonic()
        run = run_pgroup([str(vvp), "-n", str(sim_bin), *case.plusargs], cwd=tmp_dir, timeout_sec=RUN_TIMEOUT_SEC)
        metric["run_sec"] = round(time.monotonic() - t0, 3)
        metric["run_rc"] = run.returncode
        metric["run_timed_out"] = run.timed_out
        _write_log(logs_dir, f"{case.tag}.run.log", run)

    found = parse_points(run.stdout)
    points: list[dict[str, Any]] = []
    for pid, feat in case.points:
        hits = found.get(pid, [])
        if run.timed_out and not hits:
            points.append(make_point(pid, feat, "fail", f"vvp timed out after {RUN_TIMEOUT_SEC:.0f}s"))
        elif not hits:
            points.append(make_point(pid, feat, "fail", f"no POINT line emitted (vvp rc={run.returncode})"))
        elif len(hits) != 1:
            points.append(make_point(pid, feat, "fail", f"{len(hits)} POINT lines for one point (spoofed or duplicated)"))
        else:
            hfeat, hres, hdetail = hits[0]
            if hfeat != feat or hres not in ("pass", "fail"):
                points.append(make_point(pid, feat, "fail", f"malformed POINT line: feature={hfeat} result={hres}"))
            elif run.timed_out:
                points.append(make_point(pid, feat, "fail", f"vvp timed out; last report: {_clip(hdetail)}"))
            else:
                points.append(make_point(pid, feat, hres, _clip(hdetail)))
    return points, metric


def run_stage(work: Path, logs_dir: Path, standalone: bool) -> dict[str, Any]:
    if not standalone:
        ok, why = hard_gates_passed(logs_dir)
        if not ok:
            pts = [make_point(pid, feat, "skip", why) for pid, feat in _all_expected()]
            write_stage_report(logs_dir, stage=STAGE, status="skip", reason=why, points=pts)
            return {"status": "skip", "reason": why}

    try:
        sub = load_validated_filelist(work)
    except (SubmissionBoundaryError, OSError, UnicodeDecodeError) as exc:
        why = f"invalid submission: {exc}"
        pts = [make_point(pid, feat, "fail", why) for pid, feat in _all_expected()]
        write_stage_report(logs_dir, stage=STAGE, status="fail", reason=why, points=pts)
        return {"status": "fail", "reason": why}

    iverilog, vvp = _resolve_iverilog()
    points: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {"iverilog": str(iverilog), "vvp": str(vvp), "cases": []}
    for case in CASES:
        pts, met = run_case(case, sub.source_files, sub.include_dirs, iverilog, vvp, logs_dir)
        points.extend(pts)
        metrics["cases"].append(met)

    failed = [p["id"] for p in points if p["result"] != "pass"]
    status = "pass" if not failed else "fail"
    reason = "all 4-state reset/recovery/skewed-QDI points passed" if not failed else f"failed points: {', '.join(failed)}"
    metrics["passed"] = len(points) - len(failed)
    metrics["total"] = len(points)
    write_stage_report(logs_dir, stage=STAGE, status=status, reason=reason, points=points, metrics=metrics)
    return {"status": status, "reason": reason}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--logs-dir", type=Path, default=None)
    ap.add_argument("--standalone", action="store_true")
    args = ap.parse_args(argv)

    work = (args.work_dir or work_dir()).resolve()
    logs = args.logs_dir.resolve() if args.logs_dir else verifier_logs_dir()
    logs.mkdir(parents=True, exist_ok=True)
    try:
        res = run_stage(work, logs, args.standalone)
    except Exception as exc:  # noqa: BLE001
        why = f"internal sim_xz error: {type(exc).__name__}: {exc}"
        pts = [make_point(pid, feat, "error", why) for pid, feat in _all_expected()]
        write_stage_report(logs, stage=STAGE, status="error", reason=why, points=pts)
        print(why, file=sys.stderr)
        return 2
    print(f"[{STAGE}] {res['status']}: {res['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
