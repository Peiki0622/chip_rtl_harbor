"""Stage `cdc`: netlist-level CDC & RDC verification via open-source `cdc-verify`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.eda import build_eda_env, run_pgroup  # noqa: E402
from common.report_io import HARD_GATE_FEATURES, verifier_logs_dir, write_stage_report  # noqa: E402

STAGE = "cdc"
CDC_DIR = Path(__file__).resolve().parent
CONFIG_PATH = CDC_DIR / 'async_2phase_handshake_bridge.cdc.json'


def resolve_cdc_verify() -> Path:
    override = os.environ.get("CDC_VERIFY_BIN", "").strip()
    if override:
        p = Path(override)
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()
    found = shutil.which("cdc-verify", path=build_eda_env().get("PATH"))
    if found:
        p = Path(found)
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()
    raise FileNotFoundError(
        "`cdc-verify` binary not found on PATH (or CDC_VERIFY_BIN); "
        "build the runtime image via `docker/Dockerfile` or install from "
        "https://github.com/Peiki0622/cdc_verifier "
        "(`cargo install --git https://github.com/Peiki0622/cdc_verifier.git --locked`)"
    )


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
    ok, why = _check_hard_passed(logs)
    if not ok:
        write_stage_report(logs, stage=STAGE, status="skip", reason=why)
        return 0

    netlist = logs / "work_netlist_default.json"
    if not netlist.is_file():
        write_stage_report(logs, stage=STAGE, status="skip", reason="work_netlist_default.json not available")
        return 0

    stage_out = logs / "stage_reports" / f"{STAGE}.json"
    stage_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(resolve_cdc_verify()),
        "lint",
        "--profile",
        "benchmark",
        "--defer-reconvergence",
        "--netlist",
        str(netlist),
        "--config",
        str(CONFIG_PATH),
        "--emit-stage-report",
        str(stage_out),
        "--emit-plan",
        str(logs / "cdc_plan.json"),
        "--format",
        "json",
        "-o",
        str(logs / "cdc_report.json"),
    ]
    res = run_pgroup(cmd, cwd=logs, timeout_sec=90.0)
    if res.timed_out:
        write_stage_report(logs, stage=STAGE, status="error", reason="cdc-verify timed out after 90s")
        return 2
    if res.returncode not in (0, 1) or not stage_out.is_file():
        tail = (res.stderr or res.stdout)[-500:].strip()
        write_stage_report(
            logs,
            stage=STAGE,
            status="error",
            reason=f"cdc-verify failed (rc={res.returncode}): {tail}",
        )
        return 2
    doc = json.loads(stage_out.read_text(encoding="utf-8"))
    return 2 if doc.get("status") == "error" else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None, help="accepted for uniform stage CLI; unused")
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
