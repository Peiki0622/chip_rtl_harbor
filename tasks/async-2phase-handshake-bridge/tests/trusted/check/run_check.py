"""Stage `check`: SYN-001 filelist boundary, SYN-002 syntax/elaboration gates, IFACE-001, T01 output structure."""

from __future__ import annotations

import argparse
import shutil
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check import elab_gate, syntax_gate  # noqa: E402
from common.filelist import SubmissionBoundaryError, load_validated_filelist  # noqa: E402
from common.report_io import (  # noqa: E402
    FUNCTIONAL_FEATURES,
    make_point,
    trusted_dir,
    verifier_logs_dir,
    work_dir,
    write_stage_report,
)

STAGE = "check"
IFACE_FEATURE = 'IFACE-001'
CHECK_T01 = "T01" in FUNCTIONAL_FEATURES


def _pt(pid: str, feat: str, ok: bool, detail: str) -> dict:
    return make_point(pid, feat, "pass" if ok else "fail", detail[:4000])


def run(work: Path, logs: Path) -> int:
    t0 = time.monotonic()
    points: list[dict] = []
    try:
        sub = load_validated_filelist(work)
    except (SubmissionBoundaryError, UnicodeDecodeError, OSError) as exc:
        points.append(_pt("SYN-001-FILELIST", "SYN-001", False, str(exc)))
        skip_items: list[tuple[str, str]] = [
            ("SYN-002-SYNTAX", "SYN-002"),
            (f"{IFACE_FEATURE}-PORTS-default", IFACE_FEATURE),
        ]
        if CHECK_T01:
            skip_items.append(("T01-STRUCT", "T01"))
        for pid, feat in skip_items:
            points.append(make_point(pid, feat, "skip", "no valid submission"))
        write_stage_report(logs, stage=STAGE, status="fail", reason=f"filelist rejected: {exc}", points=points)
        return 0
    points.append(_pt("SYN-001-FILELIST", "SYN-001", True, f"{len(sub.source_files)} source file(s)"))

    hits = syntax_gate.scan_files(list(sub.source_files))
    points.append(_pt("SYN-002-SYNTAX", "SYN-002", not hits, "\n".join(hits) or "no forbidden constructs"))

    scratch = logs / "check_work"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    ref_sv = trusted_dir() / "interface_ref.sv"
    netlist = None
    for cfg in elab_gate.CONFIGS:
        res = elab_gate.elaborate(sub, cfg, scratch)
        points.append(
            _pt(
                f"SYN-002-ELAB-{cfg}",
                "SYN-002",
                res.ok,
                "ok" if res.ok else f"failed at yosys step `{res.failed_step}`:\n{res.log_tail}",
            )
        )
        if res.ports_json is None:
            points.append(_pt(f"{IFACE_FEATURE}-PORTS-{cfg}", IFACE_FEATURE, False, "design did not elaborate"))
        else:
            errs = elab_gate.compare_interface(
                res.ports_json,
                elab_gate.reference_ports(cfg, ref_sv, scratch),
                with_params=(cfg == "default"),
            )
            points.append(
                _pt(
                    f"{IFACE_FEATURE}-PORTS-{cfg}",
                    IFACE_FEATURE,
                    not errs,
                    "\n".join(errs) or "ports/parameters match interface_ref",
                )
            )
        if cfg == "default" and res.netlist_json is not None:
            netlist = logs / "work_netlist_default.json"
            shutil.copyfile(res.netlist_json, netlist)

    if CHECK_T01:
        if netlist is None:
            (logs / "work_netlist_default.json").unlink(missing_ok=True)
            points.append(_pt("T01-STRUCT", "T01", False, "no flattened default netlist available"))
        else:
            errs = elab_gate.t01_violations(netlist)
            points.append(
                _pt(
                    "T01-STRUCT",
                    "T01",
                    not errs,
                    "\n".join(errs[:40])
                    or "all output cones contain only local register state and optional local reset gating",
                )
            )

    for junk in scratch.glob("*.json"):
        junk.unlink()
    failed = [p["id"] for p in points if p["result"] != "pass"]
    write_stage_report(
        logs,
        stage=STAGE,
        status="fail" if failed else "pass",
        reason=f"failed points: {', '.join(failed)}" if failed else "all static gates passed",
        points=points,
        metrics={
            "elapsed_sec": round(time.monotonic() - t0, 2),
            "source_files": [str(f) for f in sub.source_files],
        },
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--logs-dir", type=Path, default=None)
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
