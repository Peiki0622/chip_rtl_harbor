"""Stage `async_xray`: netlist-level QDI clockless structural & oscillation audit."""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from async_xray.netlist_audit import audit_netlist  # noqa: E402
from common.report_io import HARD_GATE_FEATURES, make_point, verifier_logs_dir, write_stage_report  # noqa: E402

STAGE = "async_xray"


def _check_hard_passed(logs: Path) -> tuple[bool, str]:
    for st in ("env", "check"):
        p = logs / "stage_reports" / f"{st}.json"
        if not p.is_file():
            return False, f"prior stage `{st}` did not produce a report"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if st == "env" and doc.get("status") != "pass":
            return False, "stage `env` did not pass"
        if st == "check":
            pts = [pt for pt in doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
            bad = [pt["id"] for pt in pts if pt.get("result") != "pass"]
            if not pts or bad:
                return False, f"check hard gate failed: {', '.join(bad) or 'no points'}"
    return True, "ok"


def run(logs: Path) -> int:
    t0 = time.monotonic()
    ok, why = _check_hard_passed(logs)
    if not ok:
        write_stage_report(logs, stage=STAGE, status="skip", reason=why)
        return 0

    netlist = logs / "work_netlist_8.json"
    if not netlist.is_file():
        write_stage_report(logs, stage=STAGE, status="skip", reason="work_netlist_8.json not available")
        return 0

    r = audit_netlist(netlist)
    p_syn = make_point(
        "ASYNC-XRAY-STRUCT",
        "SYN-002",
        "pass" if not r["violations"] else "fail",
        "\n".join(r["violations"][:30])
        or f"{r['latch_cells']} latches, {r['comb_cells']} comb cells, {r['comb_sccs']} comb SCCs, 0 violations",
    )
    p_dr = make_point(
        "ASYNC-XRAY-DUALRAIL",
        "T01",
        "pass" if not r["dualrail_violations"] else "fail",
        "\n".join(r["dualrail_violations"][:30]) or "all output dual-rail pairs structurally independent",
    )
    pts = [p_syn, p_dr]
    bad = [p["id"] for p in pts if p["result"] != "pass"]
    write_stage_report(
        logs,
        stage=STAGE,
        status="fail" if bad else "pass",
        reason="QDI netlist structural checks passed" if not bad else f"failed: {', '.join(bad)}",
        points=pts,
        metrics={
            "latch_cells": r["latch_cells"],
            "comb_cells": r["comb_cells"],
            "comb_sccs": r["comb_sccs"],
            "osc_sccs": r["osc_sccs"],
            "elapsed_sec": round(time.monotonic() - t0, 2),
        },
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None, help="accepted for a uniform stage CLI; unused")
    ap.add_argument("--logs-dir", type=Path, default=None)
    a = ap.parse_args()
    logs = (a.logs_dir or verifier_logs_dir()).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    try:
        return run(logs)
    except Exception as exc:
        traceback.print_exc()
        write_stage_report(logs, stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
