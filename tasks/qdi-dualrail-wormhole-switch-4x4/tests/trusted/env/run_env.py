"""Stage `env`: confirm the sealed verifier toolchain and SKY130HD PDK are discoverable."""

from __future__ import annotations

import argparse
import shutil
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.eda import build_eda_env, discover_sky130_pdk, find_eda_tool  # noqa: E402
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
        lib, tlef, clef = discover_sky130_pdk()
        found["sky130_liberty"] = str(lib)
        found["sky130_tlef"] = str(tlef)
        found["sky130_clef"] = str(clef)
    except FileNotFoundError:
        missing.append("sky130hd_pdk")

    if missing:
        write_stage_report(logs, stage=STAGE, status="error", reason=f"missing tools/pdk: {', '.join(missing)}",
                           metrics={"found": found, "missing": missing})
        return 3
    write_stage_report(logs, stage=STAGE, status="pass", reason="all verifier tools and SKY130HD PDK found",
                       metrics={"found": found})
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
