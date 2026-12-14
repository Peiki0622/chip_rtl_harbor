#!/usr/bin/env python3
"""Public dual-scale (`RAW_ENTRIES=12` & `RAW_ENTRIES=24`) elaboration & Stage-1
planning completeness check for `task-easy-02-spec-raw-cam`.

Examples:
  - Validate skeleton RTL port/parameter elaboration only:
      python3 public/smoke_test/run_public_check.py --skip-stage1-doc-check
  - Validate full candidate submission in `public/`:
      python3 public/smoke_test/run_public_check.py
  - Validate an external reference/candidate directory without modifying `public/`:
      python3 public/smoke_test/run_public_check.py --candidate-dir trusted/reference_solutions/golden_uarch_range_cam
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess


PUBLIC_DIR = Path(__file__).resolve().parent.parent
TASK_ROOT = PUBLIC_DIR.parent
SHARED_DIR = PUBLIC_DIR / "rtl/shared"
PARENT_RTL = PUBLIC_DIR / "rtl/parent/uarch_raw_cam_parent.sv"
DEFAULT_CAND_DIR = PUBLIC_DIR / "rtl/candidate"
PPA_IMAGE = "judebench-ppa:v1"


def _resolve_rtl_files(rtl_target: Path) -> list[Path]:
    if rtl_target.is_file():
        return [rtl_target.resolve()]
    if rtl_target.is_dir():
        svs = sorted(rtl_target.glob("*.sv")) + sorted(rtl_target.glob("*.v"))
        if not svs and (rtl_target / "rtl/candidate").is_dir():
            rd = rtl_target / "rtl/candidate"
            svs = sorted(rd.glob("*.sv")) + sorted(rd.glob("*.v"))
        return [p.resolve() for p in svs]
    return []


def _elaborate_local(shared_sv: list[Path], cand_sv: list[Path]) -> str | None:
    verilator = shutil.which("verilator")
    yosys = shutil.which("yosys")
    iverilog = shutil.which("iverilog")

    used: list[str] = []
    if verilator:
        for entries in (12, 24):
            cmd = [
                verilator,
                "--lint-only",
                "-Wall",
                "-Wno-fatal",
                "-Wno-DECLFILENAME",
                "-Wno-UNUSED",
                "-Wno-UNDRIVEN",
                "-Wno-VARHIDDEN",
                "-Wno-UNOPTFLAT",
                f"-GRAW_ENTRIES={entries}",
                "-GPA_W=12",
                "-GPC_W=10",
                f"-I{SHARED_DIR}",
                "--top-module",
                "uarch_raw_cam_parent",
                *[str(p) for p in shared_sv],
                *[str(p) for p in cand_sv],
                str(PARENT_RTL),
            ]
            subprocess.run(cmd, check=True)
        used.append("verilator")

    if yosys:
        hp = subprocess.run([yosys, "-p", "help read_slang"], capture_output=True, text=True)
        if hp.returncode == 0 and "No such command" not in (hp.stdout + hp.stderr):
            for entries in (12, 24):
                cmd = [
                    yosys,
                    "-q",
                    "-p",
                    (
                        f"read_slang -I {SHARED_DIR} --allow-use-before-declare "
                        f"--top uarch_raw_cam_parent -G RAW_ENTRIES={entries} -G PA_W=12 -G PC_W=10 "
                        f"{' '.join(str(p) for p in shared_sv)} "
                        f"{' '.join(str(p) for p in cand_sv)} {PARENT_RTL}; "
                        f"hierarchy -check -top uarch_raw_cam_parent; proc; opt_clean"
                    ),
                ]
                subprocess.run(cmd, check=True)
            used.append("yosys-slang")

    if iverilog:
        for entries in (12, 24):
            cmd = [
                iverilog,
                "-g2012",
                "-t",
                "null",
                "-s",
                "uarch_raw_cam_parent",
                "-P",
                f"uarch_raw_cam_parent.RAW_ENTRIES={entries}",
                "-I",
                str(SHARED_DIR),
                *[str(p) for p in shared_sv],
                *[str(p) for p in cand_sv],
                str(PARENT_RTL),
            ]
            subprocess.run(cmd, check=True)
        used.append("iverilog")

    return "+".join(used) if used else None


def _elaborate_via_docker(cand_sv: list[Path]) -> str:
    docker_prefix = shlex.split(os.environ.get("JUDEBENCH_DOCKER_COMMAND", "sudo -n docker"))
    uid_gid = f"{os.getuid()}:{os.getgid()}"
    mounts = ["-v", f"{TASK_ROOT}:/task:ro"]
    cand_in_c: list[str] = []
    for idx, p in enumerate(cand_sv):
        try:
            rel = p.relative_to(TASK_ROOT)
            cand_in_c.append(f"/task/{rel}")
        except ValueError:
            cpath = f"/cand_ext_{idx}/{p.name}"
            mounts.extend(["-v", f"{p.parent}:/cand_ext_{idx}:ro"])
            cand_in_c.append(cpath)

    cand_str = " ".join(cand_in_c)
    script = (
        "set -e\n"
        "SHARED='/task/public/rtl/shared/uarch_dff.sv /task/public/rtl/shared/uarch_dffr.sv'\n"
        "PARENT='/task/public/rtl/parent/uarch_raw_cam_parent.sv'\n"
        f"CAND='{cand_str}'\n"
        "for ne in 12 24; do\n"
        "  verilator --lint-only -Wall -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSED -Wno-UNDRIVEN "
        "-Wno-VARHIDDEN -Wno-UNOPTFLAT -GRAW_ENTRIES=$ne -GPA_W=12 -GPC_W=10 "
        "-I/task/public/rtl/shared --top-module uarch_raw_cam_parent $SHARED $CAND $PARENT\n"
        "  iverilog -g2012 -t null -s uarch_raw_cam_parent -P uarch_raw_cam_parent.RAW_ENTRIES=$ne "
        "-I /task/public/rtl/shared $SHARED $CAND $PARENT\n"
        "done\n"
    )
    cmd = docker_prefix + [
        "run",
        "--rm",
        "--network",
        "none",
        "--cpus=1.5",
        "--memory=2g",
        "--pids-limit=128",
        "--user",
        uid_gid,
        *mounts,
        PPA_IMAGE,
        "bash",
        "-lc",
        script,
    ]
    subprocess.run(cmd, check=True, timeout=120)
    return f"docker({PPA_IMAGE}):verilator+iverilog"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--candidate-dir",
        type=Path,
        default=None,
        help="Optional directory containing arch_plan.json, candidate_spec.md, and uarch_raw_cam_core.sv",
    )
    ap.add_argument(
        "--candidate-rtl",
        type=Path,
        default=None,
        help="Optional candidate .sv file or RTL directory (defaults to public/rtl/candidate/)",
    )
    ap.add_argument(
        "--check-stage1",
        action="store_true",
        help="Strictly require arch_plan.json and candidate_spec.md to be filled even on skeleton RTL",
    )
    ap.add_argument(
        "--skip-stage1-doc-check",
        "--allow-skeleton",
        action="store_true",
        dest="skip_stage1_doc_check",
        help="Only check dual-scale (RAW_ENTRIES=12 & 24) RTL syntax elaboration and parent port binding",
    )
    args = ap.parse_args()

    if args.candidate_dir is not None:
        cdir = args.candidate_dir.resolve()
        plan_file = cdir / "arch_plan.json"
        spec_file = cdir / "candidate_spec.md"
        rtl_target = args.candidate_rtl.resolve() if args.candidate_rtl else cdir
    else:
        plan_file = PUBLIC_DIR / "arch_plan.json"
        spec_file = PUBLIC_DIR / "candidate_spec.md"
        rtl_target = args.candidate_rtl.resolve() if args.candidate_rtl else DEFAULT_CAND_DIR

    cand_sv = _resolve_rtl_files(rtl_target)
    if not cand_sv:
        raise SystemExit(f"PUBLIC CHECK FAIL: no RTL files found under {rtl_target}")

    is_initial_skeleton = all(
        "Replace the skeleton default tie-offs below" in p.read_text(errors="replace")
        for p in cand_sv
    )
    strict_stage1 = (not args.skip_stage1_doc_check) and (
        args.check_stage1 or (args.candidate_dir is not None) or (not is_initial_skeleton)
    )

    if strict_stage1:
        if not plan_file.is_file() or not spec_file.is_file():
            raise SystemExit(f"PUBLIC CHECK FAIL: missing Stage-1 files ({plan_file} / {spec_file}).")
        plan = json.loads(plan_file.read_text())
        null_keys = [k for k, v in plan.items() if v is None]
        if null_keys:
            raise SystemExit(f"PUBLIC CHECK FAIL: arch_plan.json still has null fields: {null_keys}")

        spec_text = spec_file.read_text()
        if "TODO" in spec_text or len(spec_text.strip()) < 150:
            raise SystemExit(
                "PUBLIC CHECK FAIL: candidate_spec.md still contains TODO placeholders or is incomplete."
            )
    elif is_initial_skeleton and not args.skip_stage1_doc_check:
        print(
            "[INFO] Initial skeleton stub detected; checking dual-scale RTL elaboration "
            "(Stage-1 doc check enforces automatically once candidate RTL is edited or --check-stage1 is passed)."
        )

    for p in cand_sv:
        for ln in p.read_text(errors="replace").splitlines():
            if "`include" in ln and ("uarch_dff.sv" in ln or "uarch_dffr.sv" in ln):
                raise SystemExit(
                    f"PUBLIC CHECK FAIL: {p.name} must not `include uarch_dff.sv/uarch_dffr.sv (compiled via shared/)."
                )

    shared_sv = [SHARED_DIR / "uarch_dff.sv", SHARED_DIR / "uarch_dffr.sv"]
    tools_used = _elaborate_local(shared_sv, cand_sv)
    if tools_used is None:
        tools_used = _elaborate_via_docker(cand_sv)

    mode_note = "Stage-1 + RTL full mode" if strict_stage1 else "RTL-only skeleton mode"
    print(
        f"PUBLIC CHECK PASS ({mode_note}, {tools_used}): "
        "uarch_raw_cam_parent + uarch_raw_cam_core elaborate cleanly at RAW_ENTRIES=12 & RAW_ENTRIES=24."
    )


if __name__ == "__main__":
    main()
