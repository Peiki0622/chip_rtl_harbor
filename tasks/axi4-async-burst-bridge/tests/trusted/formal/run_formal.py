"""Stage `formal`: sealed CDC proof (`cdc-verify prove`) and multi-clock SymbiYosys checks."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cdc.run_cdc import CONFIG_PATH, resolve_cdc_verify  # noqa: E402
from common.eda import find_eda_tool, run_pgroup  # noqa: E402
from common.filelist import load_validated_filelist  # noqa: E402
from common.report_io import (  # noqa: E402
    FUNCTIONAL_FEATURES,
    HARD_GATE_FEATURES,
    make_point,
    verifier_logs_dir,
    work_dir,
    write_stage_report,
)
from formal import gen_sby_harness as gen  # noqa: E402

STAGE = "formal"
DEPTH = int(os.environ.get("PCS_FORMAL_DEPTH", "20"))
TIMEOUT = int(os.environ.get("PCS_FORMAL_TIMEOUT", "150"))
MIN_DEPTH = int(os.environ.get("PCS_FORMAL_MIN_DEPTH", "14"))
CHECK_T01 = bool(gen.HAS_T01 and "T01" in FUNCTIONAL_FEATURES)
CHECK_T02 = bool(gen.HAS_T02 and "T02" in FUNCTIONAL_FEATURES)


def _prior(logs: Path) -> tuple[bool, str]:
    for stage in ("env", "check"):
        p = logs / "stage_reports" / f"{stage}.json"
        if not p.is_file():
            return False, f"prior stage `{stage}` did not produce a report"
        d = json.loads(p.read_text(encoding="utf-8"))
        if stage == "env" and d.get("status") != "pass":
            return False, "stage `env` did not pass"
        if stage == "check":
            pts = [x for x in d.get("points", []) if x.get("feature") in HARD_GATE_FEATURES]
            if not pts or any(x.get("result") != "pass" for x in pts):
                return False, f"stage `{stage}` hard gate did not pass"
    return True, "ok"


def _gray(logs: Path, keep: Path) -> dict:
    netlist = logs / "work_netlist_default.json"
    out = logs / "cdc_formal.json"
    if not netlist.is_file():
        return make_point("FORMAL-GRAY", "SYN-002", "error", "work_netlist_default.json missing")
    out.unlink(missing_ok=True)
    cmd = [
        str(resolve_cdc_verify()),
        "prove",
        "--profile",
        "benchmark",
        "--netlist",
        str(netlist),
        "--config",
        str(CONFIG_PATH),
        "--jobs",
        os.environ.get("PCS_JOBS", "3"),
        "--keep-work",
        str(keep),
        "--json",
        str(out),
    ]
    res = run_pgroup(cmd, cwd=logs, timeout_sec=TIMEOUT + 90)
    if res.timed_out:
        return make_point("FORMAL-GRAY", "SYN-002", "fail", "cdc-verify prove timed out")
    if not out.is_file() or res.returncode not in (0, 1):
        return make_point("FORMAL-GRAY", "SYN-002", "error", f"cdc-verify prove failed (rc={res.returncode})")
    fs = json.loads(out.read_text(encoding="utf-8")).get("formal", {})
    rows = fs.get("results", [])
    total = int(fs.get("obligations", 0))
    tool_errors = int(fs.get("tool_errors", 0))
    counterexamples = int(fs.get("counterexamples", 0))
    timeouts = int(fs.get("timeouts", 0))
    if tool_errors:
        return make_point("FORMAL-GRAY", "SYN-002", "error", f"cdc-verify solver tool_errors={tool_errors}")
    if total <= 0 or len(rows) != total:
        return make_point("FORMAL-GRAY", "SYN-002", "fail", f"incomplete CDC obligations ({len(rows)}/{total})")
    counter_rows = [str(r.get("obligation_id", "?")) for r in rows if r.get("outcome") == "counterexample"]
    timeout_rows = [str(r.get("obligation_id", "?")) for r in rows if r.get("outcome") == "timeout"]
    if counterexamples or counter_rows:
        return make_point(
            "FORMAL-GRAY",
            "SYN-002",
            "fail",
            "counterexamples: " + (", ".join(counter_rows) or str(counterexamples)),
        )
    if timeouts or timeout_rows:
        return make_point(
            "FORMAL-GRAY",
            "SYN-002",
            "fail",
            "timeouts: " + (", ".join(timeout_rows) or str(timeouts)),
        )
    proven = int(fs.get("proven", 0))
    bounded = int(fs.get("bounded_pass", 0))
    if proven + bounded == 0:
        return make_point("FORMAL-GRAY", "SYN-002", "fail", "all CDC obligations are unresolved")

    # Reduced obligations inherit the cover status of their equivalence-class
    # representative. Resolve that inheritance before applying the narrow
    # depth-limited-cover exception.
    by_id = {str(row.get("obligation_id", "?")): row for row in rows}

    def cover_limited(row: dict) -> bool:
        seen: set[str] = set()
        current = row
        while True:
            oid = str(current.get("obligation_id", "?"))
            if oid in seen:
                return False
            seen.add(oid)
            tail = str(current.get("log_tail", "")).lower()
            if current.get("outcome") != "unknown":
                return False
            if int(current.get("cover_hits", 0)) != 0:
                return False
            if "unreached cover statement" in tail:
                return True
            engine = str(current.get("engine", ""))
            marker = "equiv:"
            if marker not in engine:
                return False
            parent_id = engine.split(marker, 1)[1].split(")", 1)[0]
            current = by_id.get(parent_id)
            if current is None:
                return False

    unknown = []
    for row in rows:
        if row.get("outcome") != "unknown":
            if row.get("outcome") not in ("proven", "bounded_pass"):
                unknown.append(str(row.get("obligation_id", "?")))
            continue
        if not cover_limited(row):
            unknown.append(str(row.get("obligation_id", "?")))
    if unknown:
        return make_point("FORMAL-GRAY", "SYN-002", "fail", "unresolved CDC obligations: " + ", ".join(unknown))
    return make_point(
        "FORMAL-GRAY",
        "SYN-002",
        "pass",
        f"{proven} proven, {bounded} bounded_pass, {len(rows) - proven - bounded} "
        f"depth_limited_cover_unknown across {total} obligations",
    )


def _prep(work: Path, tmp: Path) -> tuple[bool, str]:
    sub = load_validated_filelist(work)
    incs = " ".join(f'-I"{p}"' for p in sub.include_dirs)
    files = " ".join(f'"{p}"' for p in sub.source_files)
    lines = [f"read_verilog -sv -defer {incs} {files}"]
    if gen.FORMAL_PARAMS:
        settings = " ".join(f"-set {k} {v}" for k, v in gen.FORMAL_PARAMS.items())
        lines.append(f"chparam {settings} {gen.TOP}")
    lines.extend([
        f"hierarchy -check -top {gen.TOP}",
        "proc",
        "opt_clean",
        "flatten",
        "opt_clean",
        "memory_map",
        "opt_dff",
        "opt_clean",
        "write_rtlil dut.il",
        "",
    ])
    (tmp / "dut_prep.ys").write_text("\n".join(lines), encoding="utf-8")
    r = run_pgroup([str(find_eda_tool("yosys")), "-q", "-s", "dut_prep.ys"], cwd=tmp, timeout_sec=180)
    return r.returncode == 0 and not r.timed_out, (r.stderr + r.stdout)[-2000:]


def _sby_parse(log: str) -> tuple[set[str], int, str]:
    failed = set(re.findall(r"Assert failed in \S+: (\S+)", log))
    failed |= set(re.findall(r"failed assertion \S+?\.(\w+) at", log))
    steps = [int(x) for x in re.findall(r"Checking assertions in step (\d+)", log)]
    m = re.search(r"DONE \((\w+)", log)
    return failed, max(steps) if steps else -1, m.group(1) if m else "NO_DONE"


def run(work: Path, logs: Path) -> int:
    start = time.monotonic()
    ok, why = _prior(logs)
    if not ok:
        write_stage_report(logs, stage=STAGE, status="skip", reason=why)
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="async-bench-formal-"))
    try:
        gray = _gray(logs, tmp / "cdc_work")
        prep_ok, prep_msg = _prep(work, tmp)
        if prep_ok and (CHECK_T01 or CHECK_T02):
            (tmp / "harness.sv").write_text(gen.harness_sv(), encoding="utf-8")
            (tmp / "job.sby").write_text(gen.sby_config(DEPTH, TIMEOUT), encoding="utf-8")
            r = run_pgroup([str(find_eda_tool("sby")), "-f", "job.sby"], cwd=tmp, timeout_sec=TIMEOUT + 90)
            slog = r.stdout + r.stderr
        else:
            r = None
            slog = prep_msg
        (logs / "formal_sby.log").write_text(slog, encoding="utf-8")
        for name in ("harness.sv", "dut_prep.ys"):
            if (tmp / name).is_file():
                shutil.copyfile(tmp / name, logs / f"formal_{name}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed, reached, verdict = _sby_parse(slog)
    complete = r is not None and verdict in ("PASS", "FAIL") and not r.timed_out
    points = [gray]
    if CHECK_T01 or CHECK_T02:
        if not prep_ok or r is None or verdict == "ERROR" or (not complete and reached + 1 < MIN_DEPTH):
            detail = "DUT preparation failed" if not prep_ok else f"sby verdict {verdict}, reached {reached + 1}"
            if CHECK_T01:
                points.append(make_point("FORMAL-T01", "T01", "fail", detail))
            if CHECK_T02:
                points.append(make_point("FORMAL-T02", "T02", "fail", detail))
        else:
            if CHECK_T01:
                points.append(
                    make_point(
                        "FORMAL-T01",
                        "T01",
                        "fail" if any(x.startswith("t01_") for x in failed) else "pass",
                        f"bounded depth {reached + 1}/{DEPTH}",
                    )
                )
            if CHECK_T02:
                points.append(
                    make_point(
                        "FORMAL-T02",
                        "T02",
                        "fail" if any(x.startswith("t02_") for x in failed) else "pass",
                        f"bounded depth {reached + 1}/{DEPTH}",
                    )
                )

    bad = [p["id"] for p in points if p["result"] != "pass"]
    write_stage_report(
        logs,
        stage=STAGE,
        status="fail" if bad else "pass",
        reason="failed: " + ", ".join(bad) if bad else "formal checks passed",
        points=points,
        metrics={
            "verdict": verdict,
            "reached_step": reached,
            "depth": DEPTH,
            "elapsed_sec": round(time.monotonic() - start, 2),
        },
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path)
    ap.add_argument("--logs-dir", type=Path)
    a = ap.parse_args()
    logs = (a.logs_dir or verifier_logs_dir()).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    try:
        return run((a.work_dir or work_dir()).resolve(), logs)
    except Exception as exc:
        traceback.print_exc()
        write_stage_report(logs, stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
