"""Stage `env`: confirm the sealed verifier toolchain is discoverable."""

from __future__ import annotations

import argparse
import shutil
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cdc.run_cdc import resolve_cdc_verify  # noqa: E402
from common.eda import build_eda_env, find_eda_tool  # noqa: E402
from common.report_io import verifier_logs_dir, write_stage_report  # noqa: E402

STAGE = "env"
EDA_TOOLS = ("yosys", "sby", "bitwuzla", "verilator", "iverilog", "vvp")
HOST_TOOLS = ("g++", "openroad")


def run(logs: Path) -> int:
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in EDA_TOOLS:
        try:
            found[name] = str(find_eda_tool(name))
        except FileNotFoundError:
            missing.append(name)
    for name in HOST_TOOLS:
        hit = shutil.which(name, path=build_eda_env().get("PATH"))
        if hit:
            found[name] = hit
        else:
            missing.append(name)
    try:
        found["cdc-verify"] = str(resolve_cdc_verify())
    except FileNotFoundError:
        missing.append("cdc-verify")
    if missing:
        write_stage_report(
            logs,
            stage=STAGE,
            status="error",
            reason=f"missing tools: {', '.join(missing)}",
            metrics={"found": found, "missing": missing},
        )
        return 3
    write_stage_report(
        logs,
        stage=STAGE,
        status="pass",
        reason="all verifier tools found",
        metrics={"found": found},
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
