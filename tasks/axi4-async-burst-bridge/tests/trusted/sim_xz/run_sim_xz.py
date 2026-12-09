"""4-state reset & staggered release simulation stage (`sim_xz`) for `axi4-async-burst-bridge`.

Compiles and runs 4-state SystemVerilog testbenches with `iverilog -g2012` and `vvp -n`,
verifying deterministic zero reset outputs (no X/Z) before the first clock edge, during runtime
asynchronous reset assertion, and across all 6 multi-domain staggered reset release permutations.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
import traceback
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
COMPILE_TIMEOUT_SEC = 60.0
RUN_TIMEOUT_SEC = 60.0

XZ_CASES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("case_xz_01_reset_quiet", "case_xz_01_reset_quiet.sv", ("T01", "T02")),
    ("case_xz_02_staggered_release", "case_xz_02_staggered_release.sv", ("T01", "T02", "T03")),
)

TARGET_CONFIG: dict[str, dict[str, int]] = {
    "default": {"ADDR_W": 24, "DATA_W": 32, "ID_W": 3, "FIFO_DEPTH": 8},
    "wide64_id4": {"ADDR_W": 32, "DATA_W": 64, "ID_W": 4, "FIFO_DEPTH": 16},
    "compact16": {"ADDR_W": 16, "DATA_W": 16, "ID_W": 2, "FIFO_DEPTH": 8},
}


def _tail(text: str, n: int = 25) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def _error_excerpt(text: str, n: int = 15) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    err_lines = [ln for ln in lines if "error:" in ln.lower() or "syntax error" in ln.lower()]
    if err_lines:
        return "\n".join(err_lines[:n])
    return "\n".join(lines[-n:])


def _parse_points(stdout: str, target: str, top_tb: str, fallback_features: tuple[str, ...]) -> list[dict[str, Any]]:
    pts: list[dict[str, Any]] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line.startswith("POINT|"):
            continue
        parts = line.split("|", 4)
        if len(parts) < 4:
            continue
        _, pid, feat, res = parts[:4]
        detail = parts[4] if len(parts) == 5 else ""
        res_norm = res.strip().lower()
        if res_norm not in ("pass", "fail"):
            res_norm = "error"
            detail = f"invalid POINT result {res!r}: {detail}"
        if feat not in SUBCHECK_TO_CLAUSE:
            pts.append(
                make_point(
                    f"{target}.{pid or top_tb}",
                    fallback_features[0],
                    "error",
                    f"unknown feature {feat!r}: {detail}",
                )
            )
            continue
        pts.append(make_point(f"{target}.{pid}", feat, res_norm, detail[:3000]))
    return pts


def _run_one(
    *,
    iverilog: Path,
    vvp: Path,
    target: str,
    params: dict[str, int],
    tb_top: str,
    tb_file: Path,
    features: tuple[str, ...],
    sources: tuple[Path, ...],
    include_dirs: tuple[Path, ...],
    tmp_dir: Path,
    timeout_sec: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    vvp_out = tmp_dir / f"{target}_{tb_top}.vvp"
    compile_argv = [
        str(iverilog),
        "-g2012",
        "-s",
        tb_top,
        "-o",
        str(vvp_out),
        *(f"-P{tb_top}.{k}={v}" for k, v in params.items()),
        *(f"-I{d}" for d in include_dirs),
        *(str(s) for s in sources),
        str(tb_file),
    ]
    t0 = time.monotonic()
    c_res = run_pgroup(compile_argv, cwd=tmp_dir, timeout_sec=COMPILE_TIMEOUT_SEC)
    c_sec = round(time.monotonic() - t0, 3)
    if c_res.timed_out or c_res.returncode != 0 or not vvp_out.is_file():
        combined = c_res.stdout + "\n" + c_res.stderr
        why = (
            f"iverilog compile failed (rc={c_res.returncode}, timed_out={c_res.timed_out}): "
            f"{_error_excerpt(combined, 15)}"
        )
        pts = [make_point(f"{target}.{tb_top}.{f}", f, "fail", why[:3000]) for f in features]
        return pts, {"compile_sec": c_sec, "run_sec": 0.0, "ok": False}

    t1 = time.monotonic()
    r_res = run_pgroup([str(vvp), "-n", str(vvp_out)], cwd=tmp_dir, timeout_sec=timeout_sec)
    r_sec = round(time.monotonic() - t1, 3)
    if r_res.timed_out or r_res.returncode != 0:
        combined = r_res.stdout + "\n" + r_res.stderr
        why = (
            f"vvp failed (rc={r_res.returncode}, timed_out={r_res.timed_out}): "
            f"{_tail(combined, 15)}"
        )
        pts = [make_point(f"{target}.{tb_top}.{f}", f, "fail", why[:3000]) for f in features]
        return pts, {"compile_sec": c_sec, "run_sec": r_sec, "ok": False}

    pts = _parse_points(r_res.stdout, target, tb_top, features)
    if not pts:
        combined = r_res.stdout + "\n" + r_res.stderr
        why = f"no POINT lines emitted by {tb_top}: {_tail(combined, 10)}"
        pts = [make_point(f"{target}.{tb_top}.{f}", f, "fail", why[:3000]) for f in features]
        return pts, {"compile_sec": c_sec, "run_sec": r_sec, "ok": False}

    ok = all(p["result"] == "pass" for p in pts)
    return pts, {"compile_sec": c_sec, "run_sec": r_sec, "ok": ok, "points": len(pts)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", type=Path, default=None, help="candidate workspace (default: $WORK_DIR or /work)")
    ap.add_argument("--logs-dir", type=Path, default=None, help="verifier log dir (default: $VERIFIER_LOGS_DIR)")
    ap.add_argument("--standalone", action="store_true", help="do not require prior hard gates to have passed")
    ap.add_argument("--timeout", type=float, default=RUN_TIMEOUT_SEC, help="per-case vvp timeout in seconds")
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

    tmp_dir = Path(tempfile.mkdtemp(prefix="async-bench-simxz-"))
    points: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {"runs": {}}
    try:
        for target, params in TARGET_CONFIG.items():
            for tb_top, tb_name, features in XZ_CASES:
                tb_file = SIM_XZ_DIR / tb_name
                if not tb_file.is_file():
                    write_stage_report(logs, stage=STAGE, status="error", reason=f"missing testbench: {tb_file}")
                    return 2
                pts, meta = _run_one(
                    iverilog=iverilog,
                    vvp=vvp,
                    target=target,
                    params=params,
                    tb_top=tb_top,
                    tb_file=tb_file,
                    features=features,
                    sources=sub.source_files,
                    include_dirs=sub.include_dirs,
                    tmp_dir=tmp_dir,
                    timeout_sec=args.timeout,
                )
                points.extend(pts)
                metrics["runs"][f"{target}.{tb_top}"] = meta
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    n_bad = sum(1 for p in points if p["result"] != "pass")
    status = "pass" if points and n_bad == 0 else "fail"
    metrics["features_covered"] = sorted({p["feature"] for p in points})
    reason = f"{len(points) - n_bad}/{len(points)} 4-state reset/X-Z points passed"
    write_stage_report(logs, stage=STAGE, status=status, reason=reason, points=points, metrics=metrics)
    print(f"[{STAGE}] {status}: {reason}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        try:
            write_stage_report(verifier_logs_dir(), stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        except Exception:  # noqa: BLE001
            pass
        sys.exit(2)
