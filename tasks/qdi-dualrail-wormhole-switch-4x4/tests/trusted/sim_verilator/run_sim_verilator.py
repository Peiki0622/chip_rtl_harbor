"""Stage `sim_verilator`: multi-parameter Verilator functional & stress suite for `qdi_wormhole_switch_4x4`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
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

STAGE = "sim_verilator"
SIM_DIR = Path(__file__).resolve().parent
FRAMEWORK_DIR = SIM_DIR / "framework"
CASES_DIR = SIM_DIR / "cases"
TOP_MODULE = "qdi_wormhole_switch_4x4"

CASE_TIMEOUT_SEC = 30.0
BUILD_TIMEOUT_SEC = 360.0


@dataclass(frozen=True)
class CaseSpec:
    name: str
    target: str
    features: tuple[str, ...]


CASES: tuple[CaseSpec, ...] = (
    CaseSpec("case_01_reset_and_skewed_protocol", "dw8_def", ("T01", "T02", "T03")),
    CaseSpec("case_02_slack_and_cutthrough", "dw8_def", ("T04", "T05")),
    CaseSpec("case_03_header_ttl_and_passthrough", "dw8_def", ("F02",)),
    CaseSpec("case_04_wormhole_atomicity", "dw8_def", ("F03",)),
    CaseSpec("case_05a_err_drain_default", "dw8_def", ("F04",)),
    CaseSpec("case_05b_port_mask_1010_dw16", "dw16_m1010", ("F01", "F02", "F04")),
    CaseSpec("case_05c_port_mask_0000", "dw8_m0000", ("F02", "F04")),
    CaseSpec("case_06a_crc8_dw8", "dw8_def", ("F05",)),
    CaseSpec("case_06b_crc8_dw16", "dw16_def", ("F01", "F05")),
    CaseSpec("case_07_isolation_permutation_ordering", "dw8_def", ("F06", "F07")),
    CaseSpec("case_08_fairness_and_bounded_wait", "dw8_def", ("T06", "F08")),
)

TARGET_CFG: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "dw8_def":    (("-GDATA_W=8",  "-GPORT_EN_MASK=4'b1111"), ("-DQDI_DATA_W=8",  "-DQDI_PORT_MASK=15")),
    "dw16_def":   (("-GDATA_W=16", "-GPORT_EN_MASK=4'b1111"), ("-DQDI_DATA_W=16", "-DQDI_PORT_MASK=15")),
    "dw16_m1010": (("-GDATA_W=16", "-GPORT_EN_MASK=4'b1010"), ("-DQDI_DATA_W=16", "-DQDI_PORT_MASK=10")),
    "dw8_m0000":  (("-GDATA_W=8",  "-GPORT_EN_MASK=4'b0000"), ("-DQDI_DATA_W=8",  "-DQDI_PORT_MASK=0")),
}


@dataclass
class BuildResult:
    target: str
    ok: bool
    binary: Path | None
    detail: str
    seconds: float


def _tail(text: str, n: int = 40) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def verilator_include_dir(verilator: Path) -> Path | None:
    res = run_pgroup([str(verilator), "--getenv", "VERILATOR_ROOT"], cwd=Path("/"), timeout_sec=30.0)
    if res.returncode == 0 and res.stdout.strip():
        inc = Path(res.stdout.strip()) / "include"
        if inc.is_dir():
            return inc
    cand = verilator.resolve().parent.parent / "share" / "verilator" / "include"
    return cand if cand.is_dir() else None


def strict_tb_check(target: str, mdir: Path, verilator: Path) -> tuple[bool, str]:
    inc = verilator_include_dir(verilator)
    if inc is None:
        return False, "cannot locate Verilator include directory"
    _, cdefs = TARGET_CFG[target]
    prefix = f"Vdut_{target}"
    argv = [
        "g++", "-std=c++17", "-fsyntax-only", "-Wall", "-Wextra", "-Werror",
        f"-DVM_PREFIX={prefix}",
        *cdefs,
        "-isystem", str(inc), "-isystem", str(inc / "vltstd"), f"-I{mdir}",
        f"-I{FRAMEWORK_DIR}", f"-I{CASES_DIR}",
        str(SIM_DIR / "sim_main.cpp"),
    ]
    res = run_pgroup(argv, cwd=mdir, timeout_sec=BUILD_TIMEOUT_SEC)
    if res.timed_out or res.returncode != 0:
        return False, _tail(res.stderr, 25)
    return True, "ok"


def build_target(
    target: str,
    *,
    verilator: Path,
    sources: tuple[Path, ...],
    include_dirs: tuple[Path, ...],
    build_root: Path,
    jobs: int,
    strict: bool,
) -> BuildResult:
    t0 = time.monotonic()
    prefix = f"Vdut_{target}"
    mdir = build_root / target
    mdir.mkdir(parents=True, exist_ok=True)
    main_cpp = SIM_DIR / "sim_main.cpp"
    gparams, cdefs = TARGET_CFG[target]
    cflags = " ".join([
        "-std=c++17", "-O2",
        f"-DVM_PREFIX={prefix}",
        *cdefs,
        f"-I{FRAMEWORK_DIR}",
        f"-I{CASES_DIR}",
    ])
    argv = [
        str(verilator),
        "--cc",
        "--flatten",
        "--exe",
        "--build",
        "-j",
        str(jobs),
        "--output-split",
        "5000",
        "--output-split-cfuncs",
        "500",
        "--no-timing",
        "--converge-limit",
        "2000",
        "-Wno-fatal",
        "-Wno-lint",
        "-Wno-style",
        "-Wno-UNOPTFLAT",
        "--top-module",
        TOP_MODULE,
        "--prefix",
        prefix,
        "-Mdir",
        str(mdir),
        "-o",
        f"sim_{target}",
        "-CFLAGS",
        cflags,
        "-MAKEFLAGS",
        "OPT_FAST=-O0 OPT_SLOW=-O0",
        *gparams,
        *(f"-I{d}" for d in include_dirs),
        *(str(s) for s in sources),
        str(main_cpp),
    ]
    res = run_pgroup(argv, cwd=build_root, timeout_sec=BUILD_TIMEOUT_SEC)
    dt = time.monotonic() - t0
    binary = mdir / f"sim_{target}"
    if res.timed_out:
        return BuildResult(target, False, None, f"verilator build timed out after {BUILD_TIMEOUT_SEC:.0f}s", dt)
    if res.returncode != 0 or not binary.is_file():
        detail = _tail(res.stdout + "\n" + res.stderr)
        return BuildResult(target, False, None, f"verilator build failed (rc={res.returncode}):\n{detail}", dt)
    if strict:
        ok, why = strict_tb_check(target, mdir, verilator)
        if not ok:
            return BuildResult(target, False, None, f"strict testbench check failed:\n{why}", time.monotonic() - t0)
    return BuildResult(target, True, binary, "ok", time.monotonic() - t0)


def _fail_points(spec: CaseSpec, why: str) -> list[dict[str, Any]]:
    return [make_point(f"{spec.name}.{feat}.harness", feat, "fail", why) for feat in spec.features]


def _convert_case_json(spec: CaseSpec, doc: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    raw_points = doc.get("points")
    if not isinstance(raw_points, list) or not raw_points:
        return _fail_points(spec, "case reported zero points")
    for p in raw_points:
        if not isinstance(p, dict):
            out.extend(_fail_points(spec, "malformed point record"))
            continue
        pid = str(p.get("id", ""))
        feat = str(p.get("feature", ""))
        result = p.get("result")
        detail = str(p.get("detail", ""))
        if result not in ("pass", "fail"):
            result = "fail"
            detail = f"invalid result field {p.get('result')!r}; {detail}"
        if feat not in SUBCHECK_TO_CLAUSE:
            fallback = spec.features[0]
            out.append(make_point(f"{spec.name}.{pid or 'point'}", fallback, "fail", f"unknown feature {feat!r}"))
            continue
        out.append(make_point(pid or f"{spec.name}.{feat}", feat, result, detail))
    if doc.get("ok") is False and all(p["result"] == "pass" for p in out):
        out.append(make_point(f"{spec.name}.verdict", spec.features[0], "fail", "case reported ok=false"))
    return out


def run_case(spec: CaseSpec, binary: Path, out_dir: Path, timeout_sec: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    json_path = out_dir / f"{spec.name}.json"
    if json_path.exists():
        json_path.unlink()
    t0 = time.monotonic()
    res = run_pgroup([str(binary), "--case", spec.name, "--out", str(json_path)], cwd=out_dir, timeout_sec=timeout_sec)
    dt = time.monotonic() - t0
    meta: dict[str, Any] = {"seconds": round(dt, 3), "returncode": res.returncode, "timed_out": res.timed_out}

    if res.timed_out:
        why = f"case exceeded {timeout_sec:g}s wall-clock timeout (deadlock/hang in simulation)"
        return _fail_points(spec, why), meta
    if res.returncode not in (0, 1) or not json_path.is_file():
        why = f"case process exited rc={res.returncode} (likely Did not converge / abort): {_tail(res.stderr + res.stdout, 8)}"
        return _fail_points(spec, why), meta
    try:
        doc = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError) as exc:
        return _fail_points(spec, f"unreadable case JSON: {exc}"), meta
    if not isinstance(doc, dict):
        return _fail_points(spec, "case JSON is not an object"), meta
    points = _convert_case_json(spec, doc)
    meta["points"] = len(points)
    meta["failed"] = sum(1 for p in points if p["result"] != "pass")
    return points, meta


def _default_build_root() -> Path:
    return Path(tempfile.mkdtemp(prefix="async-bench-simv-"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--logs-dir", type=Path, default=None)
    ap.add_argument("--standalone", action="store_true")
    ap.add_argument("--build-dir", type=Path, default=None)
    ap.add_argument("--keep-build", action="store_true")
    ap.add_argument("--case", action="append", default=None)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--case-timeout", type=float, default=CASE_TIMEOUT_SEC)
    ap.add_argument("--werror", action="store_true")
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
        verilator = find_eda_tool("verilator")
    except FileNotFoundError as exc:
        write_stage_report(logs, stage=STAGE, status="error", reason=str(exc))
        return 2

    selected = [c for c in CASES if not args.case or c.name in args.case]
    if not selected:
        write_stage_report(logs, stage=STAGE, status="error", reason=f"no case matches {args.case}")
        return 2
    targets = sorted({c.target for c in selected})

    tmp_owned = args.build_dir is None
    build_root = args.build_dir.resolve() if args.build_dir else _default_build_root()
    build_root.mkdir(parents=True, exist_ok=True)
    jobs = min(3, max(1, int(os.environ.get("QDI_JOBS", str(args.jobs)))))

    points: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {"build": {}, "cases": {}, "build_root": str(build_root)}
    try:
        builds: dict[str, BuildResult] = {}
        for t in targets:
            builds[t] = build_target(
                t,
                verilator=verilator,
                sources=sub.source_files,
                include_dirs=sub.include_dirs,
                build_root=build_root,
                jobs=jobs,
                strict=args.werror,
            )
            metrics["build"][t] = {
                "ok": builds[t].ok,
                "seconds": round(builds[t].seconds, 2),
                "detail": builds[t].detail if not builds[t].ok else "ok",
            }

        run_dir = build_root / "runs"
        run_dir.mkdir(parents=True, exist_ok=True)
        runnable = [c for c in selected if builds[c.target].ok]
        for c in selected:
            if not builds[c.target].ok:
                points.extend(_fail_points(c, f"{c.target} binary failed to build: {builds[c.target].detail[:2000]}"))
                metrics["cases"][c.name] = {"built": False}

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = {
                c.name: pool.submit(run_case, c, builds[c.target].binary, run_dir, args.case_timeout)  # type: ignore[arg-type]
                for c in runnable
            }
            for c in runnable:
                pts, meta = futs[c.name].result()
                points.extend(pts)
                metrics["cases"][c.name] = meta
    finally:
        if tmp_owned and not args.keep_build:
            shutil.rmtree(build_root, ignore_errors=True)

    n_bad = sum(1 for p in points if p["result"] != "pass")
    all_built = all(b["ok"] for b in metrics["build"].values())
    status = "pass" if points and n_bad == 0 and all_built else "fail"
    covered = sorted({p["feature"] for p in points})
    metrics["features_covered"] = covered
    reason = (
        f"{len(points) - n_bad}/{len(points)} simulation points passed across {len(selected)} case(s)"
        if all_built
        else "one or more Verilator binaries failed to build"
    )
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
