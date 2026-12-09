"""Verilator multi-clock simulation stage (`sim_verilator`) for `axi4-async-burst-bridge`.

Targets are parameterized from the DesignDossier; test cases are loaded dynamically from
`cases/manifest.json`. Every case executes in its own process group with a hard timeout.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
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
PRIOR_STAGES: tuple[str, ...] = ("env", "check", "cdc", "formal")
SIM_DIR = Path(__file__).resolve().parent
FRAMEWORK_DIR = SIM_DIR / "framework"
CASES_DIR = SIM_DIR / "cases"
TOP_MODULE = 'axi4_async_burst_bridge'

CASE_TIMEOUT_SEC = 90.0
BUILD_TIMEOUT_SEC = 420.0

TARGET_CONFIG: dict[str, dict[str, int]] = {'default': {'ADDR_W': 24, 'DATA_W': 32, 'ID_W': 3, 'FIFO_DEPTH': 8}, 'wide64_id4': {'ADDR_W': 32, 'DATA_W': 64, 'ID_W': 4, 'FIFO_DEPTH': 16}, 'compact16': {'ADDR_W': 16, 'DATA_W': 16, 'ID_W': 2, 'FIFO_DEPTH': 8}}


@dataclass(frozen=True)
class CaseSpec:
    name: str
    target: str
    func: str
    features: tuple[str, ...]


def load_case_manifest(cases_dir: Path) -> tuple[CaseSpec, ...]:
    """Load test cases dynamically from `<cases_dir>/manifest.json`."""
    manifest_path = cases_dir / "manifest.json"
    if not manifest_path.is_file():
        return ()
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = raw.get("cases", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError(f"invalid manifest format in {manifest_path}")
    specs: list[CaseSpec] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"malformed manifest entry in {manifest_path}: {item!r}")
        target = str(item["target"])
        if target not in TARGET_CONFIG:
            raise ValueError(f"manifest references unknown target `{target}`")
        func = str(item["func"])
        name = str(item.get("name") or f"{target}.{func}")
        features = tuple(str(f) for f in item.get("features", []))
        if not features:
            raise ValueError(f"manifest entry `{name}` must declare at least one feature")
        specs.append(CaseSpec(name=name, target=target, func=func, features=features))
    return tuple(specs)


def target_gparams(target: str) -> list[str]:
    return [f"-G{k}={v}" for k, v in TARGET_CONFIG[target].items()]


def target_defines(target: str) -> list[str]:
    return [
        *(f"-DP_{k}={v}" for k, v in TARGET_CONFIG[target].items()),
        f'-DTARGET_NAME=\\"{target}\\"',
        f'-DPCS_TARGET=\\"{target}\\"',
    ]


@dataclass
class BuildResult:
    target: str
    ok: bool
    binary: Path | None
    detail: str
    seconds: float
    case_sources: list[str] = field(default_factory=list)


def case_sources_for(target: str, cases_dir: Path) -> list[Path]:
    del target
    return [src.resolve() for src in sorted(cases_dir.glob("*.cpp"))]


def _tail(text: str, n: int = 40) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def _tb_include_flags(cases_dir: Path) -> list[str]:
    flags = [f"-I{FRAMEWORK_DIR}", f"-I{CASES_DIR}"]
    if cases_dir.resolve() != CASES_DIR.resolve():
        flags.append(f"-I{cases_dir}")
    return flags


def verilator_include_dir(verilator: Path) -> Path | None:
    res = run_pgroup([str(verilator), "--getenv", "VERILATOR_ROOT"], cwd=Path("/"), timeout_sec=30.0)
    if res.returncode == 0 and res.stdout.strip():
        inc = Path(res.stdout.strip()) / "include"
        if inc.is_dir():
            return inc
    cand = verilator.resolve().parent.parent / "share" / "verilator" / "include"
    return cand if cand.is_dir() else None


def strict_tb_check(target: str, mdir: Path, cases_dir: Path, verilator: Path) -> tuple[bool, str]:
    inc = verilator_include_dir(verilator)
    if inc is None:
        return False, "cannot locate the Verilator include directory"
    srcs = [SIM_DIR / "sim_main.cpp", *case_sources_for(target, cases_dir)]
    errors: list[str] = []
    for src in srcs:
        argv = [
            "g++", "-std=c++17", "-fsyntax-only", "-Wall", "-Wextra", "-Werror",
            "-isystem", str(inc), "-isystem", str(inc / "vltstd"), "-isystem", str(mdir),
            *[d.replace('\\"', '"') for d in target_defines(target)], *_tb_include_flags(cases_dir), str(src),
        ]
        res = run_pgroup(argv, cwd=mdir, timeout_sec=BUILD_TIMEOUT_SEC)
        if res.timed_out or res.returncode != 0:
            errors.append(f"{src.name}: {_tail(res.stderr, 20)}")
    return (not errors), "\n".join(errors) if errors else "ok"


def build_target(
    target: str,
    *,
    verilator: Path,
    sources: tuple[Path, ...],
    include_dirs: tuple[Path, ...],
    build_root: Path,
    cases_dir: Path,
    jobs: int,
    strict: bool,
) -> BuildResult:
    t0 = time.monotonic()
    prefix = "Vdut"
    mdir = build_root / target
    mdir.mkdir(parents=True, exist_ok=True)
    main_cpp = SIM_DIR / "sim_main.cpp"
    case_srcs = case_sources_for(target, cases_dir)
    if not main_cpp.is_file():
        return BuildResult(target, False, None, f"missing {main_cpp.name}", 0.0)

    cflags = " ".join(["-std=c++17", "-O2", *target_defines(target), *_tb_include_flags(cases_dir)])
    argv = [
        str(verilator),
        "--cc",
        "--exe",
        "--build",
        "-j",
        str(jobs),
        "--no-timing",
        "--timescale-override", "1ps/1ps",
        "-Wno-fatal",
        "-Wno-lint",
        "-Wno-style",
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
        "OPT_FAST=-O2",
        *target_gparams(target),
        *(f"-I{d}" for d in include_dirs),
        *(str(s) for s in sources),
        str(main_cpp),
        *(str(s) for s in case_srcs),
    ]
    res = run_pgroup(argv, cwd=build_root, timeout_sec=BUILD_TIMEOUT_SEC)
    dt = time.monotonic() - t0
    binary = mdir / f"sim_{target}"
    names = [p.name for p in case_srcs]
    if res.timed_out:
        return BuildResult(target, False, None, f"verilator build timed out after {BUILD_TIMEOUT_SEC:.0f}s", dt, names)
    if res.returncode != 0 or not binary.is_file():
        detail = _tail(res.stdout + "\n" + res.stderr)
        return BuildResult(target, False, None, f"verilator build failed (rc={res.returncode}):\n{detail}", dt, names)
    if strict:
        ok, why = strict_tb_check(target, mdir, cases_dir, verilator)
        if not ok:
            return BuildResult(
                target, False, None, f"strict testbench check failed:\n{why}", time.monotonic() - t0, names
            )
    return BuildResult(target, True, binary, "ok", time.monotonic() - t0, names)


def _error_points(spec: CaseSpec, why: str) -> list[dict[str, Any]]:
    return [make_point(f"{spec.name}.{feat}.harness", feat, "error", why) for feat in spec.features]


def _convert_case_json(spec: CaseSpec, doc: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    raw_points = doc.get("points")
    if not isinstance(raw_points, list) or not raw_points:
        return _error_points(spec, "case reported zero points")
    for p in raw_points:
        if not isinstance(p, dict):
            out.extend(_error_points(spec, "malformed point record"))
            continue
        pid = str(p.get("id", ""))
        feat = str(p.get("feature", ""))
        result = p.get("result")
        detail = str(p.get("detail", ""))
        if result not in ("pass", "fail"):
            result = "error"
            detail = f"invalid result field {p.get('result')!r}; {detail}"
        if feat not in SUBCHECK_TO_CLAUSE:
            fallback = spec.features[0]
            out.append(
                make_point(
                    f"{spec.name}.{pid or 'point'}",
                    fallback,
                    "error",
                    f"unknown feature id {feat!r}: {detail}",
                )
            )
            continue
        out.append(make_point(pid or f"{spec.name}.{feat}", feat, result, detail[:3000]))
    if doc.get("ok") is False and all(p["result"] == "pass" for p in out):
        out.append(
            make_point(
                f"{spec.name}.verdict",
                spec.features[0],
                "error",
                "case reported ok=false while all of its points passed",
            )
        )
    return out


def run_case(
    spec: CaseSpec,
    binary: Path,
    out_dir: Path,
    timeout_sec: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    json_path = out_dir / f"{spec.name}.json"
    if json_path.exists():
        json_path.unlink()
    t0 = time.monotonic()
    res = run_pgroup([str(binary), "--case", spec.func, "--out", str(json_path)], cwd=out_dir, timeout_sec=timeout_sec)
    dt = time.monotonic() - t0
    meta: dict[str, Any] = {"seconds": round(dt, 3), "returncode": res.returncode, "timed_out": res.timed_out}

    if res.timed_out:
        why = f"case exceeded {timeout_sec:g}s wall-clock timeout (hang/deadlock in simulation)"
        return _error_points(spec, why), meta
    if res.returncode not in (0, 1) or not json_path.is_file():
        why = f"case process exited rc={res.returncode} without a result: {_tail(res.stderr, 8)}"
        return _error_points(spec, why), meta
    try:
        doc = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError) as exc:
        return _error_points(spec, f"unreadable case JSON: {exc}"), meta
    if not isinstance(doc, dict):
        return _error_points(spec, "case JSON is not an object"), meta
    points = _convert_case_json(spec, doc)
    meta["points"] = len(points)
    meta["failed"] = sum(1 for p in points if p["result"] != "pass")
    return points, meta


def _default_build_root() -> Path:
    return Path(tempfile.mkdtemp(prefix="async-bench-simv-"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", type=Path, default=None, help="candidate workspace (default: $WORK_DIR or /work)")
    ap.add_argument("--logs-dir", type=Path, default=None, help="verifier log dir (default: $VERIFIER_LOGS_DIR)")
    ap.add_argument("--standalone", action="store_true", help="do not require prior stages to have passed")
    ap.add_argument("--build-dir", type=Path, default=None, help="keep Verilator build products here")
    ap.add_argument("--keep-build", action="store_true", help="do not delete the temporary build dir")
    ap.add_argument("--cases-dir", type=Path, default=CASES_DIR, help="directory holding case .cpp files and manifest.json")
    ap.add_argument("--case", action="append", default=None, help="only run this case (repeatable)")
    ap.add_argument("--jobs", type=int, default=3, help="parallel make jobs per build and parallel case runs (capped at 3)")
    ap.add_argument("--case-timeout", type=float, default=CASE_TIMEOUT_SEC)
    ap.add_argument("--werror", action="store_true", help="also compile testbench C++ with -Wall -Wextra -Werror")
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

    cases_dir = args.cases_dir.resolve()
    all_cases = load_case_manifest(cases_dir)
    if not all_cases:
        write_stage_report(logs, stage=STAGE, status="skip", reason=f"no cases defined in {cases_dir / 'manifest.json'}")
        return 0

    selected = [c for c in all_cases if not args.case or c.name in args.case or c.func in args.case]
    if not selected:
        write_stage_report(logs, stage=STAGE, status="error", reason=f"no case matches {args.case}")
        return 2
    targets = sorted({c.target for c in selected})

    tmp_owned = args.build_dir is None
    build_root = args.build_dir.resolve() if args.build_dir else _default_build_root()
    build_root.mkdir(parents=True, exist_ok=True)
    jobs = min(3, max(1, int(os.environ.get("PCS_JOBS", str(args.jobs)))))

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
                cases_dir=cases_dir,
                jobs=jobs,
                strict=args.werror,
            )
        for t, b in builds.items():
            metrics["build"][t] = {
                "ok": b.ok,
                "seconds": round(b.seconds, 2),
                "case_sources": b.case_sources,
                "detail": b.detail if not b.ok else "ok",
            }

        run_dir = build_root / "runs"
        run_dir.mkdir(parents=True, exist_ok=True)
        runnable = [c for c in selected if builds[c.target].ok]
        for c in selected:
            if not builds[c.target].ok:
                points.extend(_error_points(c, f"{c.target} binary failed to build: {builds[c.target].detail[:2000]}"))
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
