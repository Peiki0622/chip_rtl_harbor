#!/usr/bin/env python3
"""Public compile/elaboration & optional Stage-1 planning check for `task-easy-01-ring-id-wrap`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys


PUBLIC_DIR = Path(__file__).resolve().parent.parent
SHARED_DIR = PUBLIC_DIR / "rtl/shared"
PARENT_RTL = PUBLIC_DIR / "rtl/parent/uarch_stid_wrap_parent.sv"
DEFAULT_CAND_DIR = PUBLIC_DIR / "rtl/candidate"


def _validate_stage1(plan_file: Path, spec_file: Path, strict: bool) -> None:
    if not plan_file.is_file() or not spec_file.is_file():
        if strict:
            raise SystemExit(f"PUBLIC CHECK FAIL: missing Stage-1 file ({plan_file} or {spec_file})")
        return

    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    null_keys = [k for k, v in plan.items() if v is None]
    spec_text = spec_file.read_text(encoding="utf-8")
    has_todo = ("TODO" in spec_text) or (len(spec_text.strip()) < 150)

    if null_keys or has_todo:
        if strict:
            if null_keys:
                raise SystemExit(f"PUBLIC CHECK FAIL: arch_plan.json still has null fields: {null_keys}")
            raise SystemExit("PUBLIC CHECK FAIL: candidate_spec.md still contains TODO placeholders or is incomplete.")
        print(
            "[INFO] Stage-1 planning templates are in initial unfilled state "
            "(pass --check-stage1 after completing arch_plan.json & candidate_spec.md)."
        )
    else:
        print("[PASS] Stage-1 planning files (arch_plan.json & candidate_spec.md) populated.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidate-dir",
        type=Path,
        default=None,
        help="Optional directory containing uarch_stid_wrap_core.sv (and optional arch_plan.json / candidate_spec.md)",
    )
    parser.add_argument(
        "--check-stage1",
        action="store_true",
        help="Strictly require arch_plan.json and candidate_spec.md to be non-null and free of TODO placeholders",
    )
    args = parser.parse_args()

    if args.candidate_dir is not None:
        cdir = args.candidate_dir.resolve()
        cand_sv = sorted(cdir.glob("*.sv")) or sorted((cdir / "rtl/candidate").glob("*.sv"))
        plan_file = (cdir / "arch_plan.json") if (cdir / "arch_plan.json").is_file() else (PUBLIC_DIR / "arch_plan.json")
        spec_file = (
            (cdir / "candidate_spec.md")
            if (cdir / "candidate_spec.md").is_file()
            else (PUBLIC_DIR / "candidate_spec.md")
        )
        strict_stage1 = args.check_stage1 or ((cdir / "arch_plan.json").is_file() and (cdir / "candidate_spec.md").is_file())
    else:
        cand_sv = sorted(DEFAULT_CAND_DIR.glob("*.sv")) + sorted(DEFAULT_CAND_DIR.glob("*.v"))
        plan_file = PUBLIC_DIR / "arch_plan.json"
        spec_file = PUBLIC_DIR / "candidate_spec.md"
        strict_stage1 = args.check_stage1

    if not cand_sv:
        raise SystemExit("PUBLIC CHECK FAIL: no RTL files found for candidate.")

    _validate_stage1(plan_file, spec_file, strict=strict_stage1)

    shared_sv = [SHARED_DIR / "uarch_dff.sv", SHARED_DIR / "uarch_dffr.sv"]
    for req in [*shared_sv, SHARED_DIR / "uarch_header.sv", PARENT_RTL, *cand_sv]:
        if not req.is_file():
            raise SystemExit(f"PUBLIC CHECK FAIL: missing required RTL file {req}")

    iverilog = shutil.which("iverilog")
    verilator = shutil.which("verilator")
    if not iverilog and not verilator:
        raise SystemExit("Neither iverilog nor verilator found in PATH.")

    if iverilog:
        for sb, raw in ((12, 8), (20, 16)):
            cmd = [
                iverilog,
                "-g2012",
                "-t",
                "null",
                "-s",
                "uarch_stid_wrap_parent",
                "-P",
                f"uarch_stid_wrap_parent.SB_SIZE={sb}",
                "-P",
                f"uarch_stid_wrap_parent.RAW_ENTRIES={raw}",
                "-I",
                str(SHARED_DIR),
                *[str(p) for p in shared_sv],
                *[str(p) for p in cand_sv],
                str(PARENT_RTL),
            ]
            subprocess.run(cmd, check=True)
        print("[PASS] Icarus Verilog dual-scale elaboration succeeded (SB_SIZE=12/RAW=8 & SB_SIZE=20/RAW=16).")

    if verilator:
        for sb, raw in ((12, 8), (20, 16)):
            cmd = [
                verilator,
                "--lint-only",
                "-Wall",
                "-Wno-DECLFILENAME",
                "-Wno-UNUSED",
                "-Wno-UNDRIVEN",
                "-Wno-VARHIDDEN",
                "-Wno-UNOPTFLAT",
                f"-GSB_SIZE={sb}",
                f"-GRAW_ENTRIES={raw}",
                f"-I{SHARED_DIR}",
                "--top-module",
                "uarch_stid_wrap_parent",
                *[str(p) for p in shared_sv],
                *[str(p) for p in cand_sv],
                str(PARENT_RTL),
            ]
            subprocess.run(cmd, check=True)
        print("[PASS] Verilator dual-scale lint elaboration succeeded (SB_SIZE=12/RAW=8 & SB_SIZE=20/RAW=16).")

    print("PUBLIC CHECK PASS: parent + candidate elaborate cleanly across both non-power-of-two ring scales.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
