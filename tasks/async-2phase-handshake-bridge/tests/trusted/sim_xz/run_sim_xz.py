"""4-state reset quietness and staggered release verification stage (`sim_xz`) using Icarus Verilog."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

_TRUSTED = Path(__file__).resolve().parents[1]
if str(_TRUSTED) not in sys.path:
    sys.path.insert(0, str(_TRUSTED))

from common.eda import find_eda_tool, run_pgroup  # noqa: E402
from common.filelist import SubmissionBoundaryError, load_validated_filelist  # noqa: E402
from common.report_io import (  # noqa: E402
    SUBCHECK_TO_CLAUSE,
    hard_gates_passed,
    make_point,
    verifier_logs_dir,
    work_dir,
    write_stage_report,
)

STAGE = "sim_xz"
SIM_XZ_DIR = Path(__file__).resolve().parent
DEFAULT_TIMEOUT_SEC = 60.0


def _default_build_root() -> Path:
    return Path(tempfile.mkdtemp(prefix="async-bench-simxz-"))


def _tail(text: str, n: int = 25) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def _parse_points(stdout: str, case_name: str) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line.startswith("POINT|"):
            continue
        parts = line.split("|", 4)
        if len(parts) < 4:
            continue
        pid = parts[1].strip() or f"{case_name}.point"
        feat = parts[2].strip()
        res = parts[3].strip().lower()
        detail = parts[4].strip() if len(parts) > 4 else ""
        if res not in ("pass", "fail"):
            res = "error"
            detail = f"invalid result '{parts[3]}': {detail}"
        if feat not in SUBCHECK_TO_CLAUSE:
            points.append(
                make_point(
                    f"{case_name}.{pid}",
                    "T01",
                    "error",
                    f"unknown feature '{feat}': {detail}",
                )
            )
            continue
        points.append(make_point(f"{case_name}.{pid}", feat, res, detail[:2000]))
    return points


def run_case(
    case_sv: Path,
    *,
    iverilog: Path,
    vvp: Path,
    sources: tuple[Path, ...],
    include_dirs: tuple[Path, ...],
    build_root: Path,
    timeout_sec: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    case_name = case_sv.stem
    out_vvp = build_root / f"{case_name}.vvp"
    t0 = time.monotonic()

    compile_cmd = [
        str(iverilog),
        "-g2012",
        "-o",
        str(out_vvp),
        *(f"-I{d}" for d in include_dirs),
        *(str(s) for s in sources),
        str(case_sv),
    ]
    c_res = run_pgroup(compile_cmd, cwd=build_root, timeout_sec=timeout_sec)
    compile_sec = round(time.monotonic() - t0, 3)
    if c_res.timed_out or c_res.returncode != 0 or not out_vvp.is_file():
        why = (
            f"iverilog compile timed out after {timeout_sec:g}s"
            if c_res.timed_out
            else f"iverilog compile failed (rc={c_res.returncode}): {_tail(c_res.stderr or c_res.stdout)}"
        )
        return [make_point(f"{case_name}.compile", "T01", "fail", why)], {
            "compile_sec": compile_sec,
            "compiled": False,
        }

    t1 = time.monotonic()
    r_res = run_pgroup([str(vvp), "-n", str(out_vvp)], cwd=build_root, timeout_sec=timeout_sec)
    run_sec = round(time.monotonic() - t1, 3)
    meta: dict[str, Any] = {
        "compile_sec": compile_sec,
        "run_sec": run_sec,
        "compiled": True,
        "returncode": r_res.returncode,
        "timed_out": r_res.timed_out,
    }
    if r_res.timed_out:
        return [
            make_point(f"{case_name}.timeout", "T01", "error", f"vvp timed out after {timeout_sec:g}s")
        ], meta

    points = _parse_points(r_res.stdout, case_name)
    if not points:
        combined_out = r_res.stdout + "\n" + r_res.stderr
        why = f"no POINT lines emitted (rc={r_res.returncode}): {_tail(combined_out)}"
        return [make_point(f"{case_name}.no_points", "T01", "error", why)], meta

    meta["points"] = len(points)
    meta["failed"] = sum(1 for p in points if p["result"] != "pass")
    return points, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", type=Path, default=None, help="candidate workspace (default: $WORK_DIR or /work)")
    ap.add_argument("--logs-dir", type=Path, default=None, help="verifier log dir (default: $VERIFIER_LOGS_DIR)")
    ap.add_argument("--standalone", action="store_true", help="do not require prior stages to have passed")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SEC, help="per-case timeout in seconds")
    args = ap.parse_args(argv)

    logs = args.logs_dir.resolve() if args.logs_dir else verifier_logs_dir()
    logs.mkdir(parents=True, exist_ok=True)
    wdir = args.work_dir.resolve() if args.work_dir else work_dir()

    if not args.standalone:
        ok, why = hard_gates_passed(logs)
        if not ok:
            write_stage_report(logs, stage=STAGE, status="skip", reason=f"skipped: {why}")
            return 0

    try:
        sub = load_validated_filelist(wdir)
    except (SubmissionBoundaryError, OSError, UnicodeDecodeError) as exc:
        write_stage_report(logs, stage=STAGE, status="fail", reason=f"submission boundary error: {exc}")
        return 0

    try:
        iverilog = find_eda_tool("iverilog")
        vvp = find_eda_tool("vvp")
    except FileNotFoundError as exc:
        write_stage_report(logs, stage=STAGE, status="error", reason=str(exc))
        return 2

    cases = sorted(SIM_XZ_DIR.glob("case_xz_*.sv"))
    if not cases:
        write_stage_report(logs, stage=STAGE, status="skip", reason="no case_xz_*.sv testbenches found")
        return 0

    build_root = _default_build_root()
    points: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {"cases": {}}
    try:
        for case_sv in cases:
            pts, meta = run_case(
                case_sv,
                iverilog=iverilog,
                vvp=vvp,
                sources=sub.source_files,
                include_dirs=sub.include_dirs,
                build_root=build_root,
                timeout_sec=args.timeout,
            )
            points.extend(pts)
            metrics["cases"][case_sv.stem] = meta
    finally:
        shutil.rmtree(build_root, ignore_errors=True)

    n_bad = sum(1 for p in points if p["result"] != "pass")
    status = "pass" if points and n_bad == 0 else "fail"
    metrics["features_covered"] = sorted({p["feature"] for p in points})
    reason = f"{len(points) - n_bad}/{len(points)} 4-state reset points passed across {len(cases)} case(s)"
    write_stage_report(logs, stage=STAGE, status=status, reason=reason, points=points, metrics=metrics)
    print(f"[{STAGE}] {status}: {reason}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        try:
            write_stage_report(verifier_logs_dir(), stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        except Exception:  # noqa: BLE001
            pass
        sys.exit(2)
