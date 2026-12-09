#!/usr/bin/env python3
"""Pre-delivery validator & optional live NOP/Oracle runner for Async RTL Benchmark tasks.

Requires only the Python 3.10+ standard library (automatically runs `ndf check` if the
`ndf` CLI is available on `PATH`).

Checks:
1. Harbor 1.4 package layout & strict public/private isolation:
   - Required files (`task.toml`, `instruction.md`, `environment/`, `solution/`, `tests/`).
   - No `Dockerfile` or `docker-compose.yaml` inside `environment/` or `tests/`.
   - No symlinks, no precompiled ELF/Mach-O/PE binaries, no `.sv`/`.v` solution leaks in `environment/rtl/`.
   - `environment/public/interface.{sv,json}` byte-identical to `tests/trusted/interface_ref.{sv,json}`.
2. `task.toml` contract:
   - `schema_version = "1.4"`, `artifacts = ["/work/rtl"]`, `no-network`, `environment_mode = "separate"`.
3. NDF 0.2 specification completeness, line budgets, and anti-leak rules:
   - Line budgets (`timing.md <= 75`, `functions.md <= 95`, `constraints.md <= 55`,
     `intent.md <= 75 + N_ports + N_params`).
   - 1:1 clause coverage between `spec/{timing,functions}.md` (`{#Txx}`, `{#Fxx}`) and
     `tests/trusted/ppa/scoring.json` `clause_weights`.
   - Zero verifier/EDA internal leakage in public `environment/spec/*.md`.
   - `ndf check --root environment` (when `ndf` binary is available).
4. Scoring & PPA calibration invariants (`scoring.json` + `reference.json`):
   - `sum(clause_weights) == 60.0`, `sum(ppa_weights) == 40.0`, `reference_fraction == 0.30`,
     `oracle_expected_reward == 0.72`.
5. Optional `--run-verifier`:
   - Stages isolated workspaces (`<= 3` CPU cores) and executes `tests/test.sh` on `NOP`
     (expects `reward == 0.0`) and `Oracle` (`solution/solve.sh`, expects `reward == 0.72`).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None

REQUIRED_FILES = (
    "task.toml",
    "instruction.md",
    "environment/ndf.yaml",
    "environment/ndf.lock",
    "environment/public/interface.sv",
    "environment/public/interface.json",
    "environment/spec/intent.md",
    "environment/spec/timing.md",
    "environment/spec/functions.md",
    "environment/spec/constraints.md",
    "environment/rtl/filelist.f",
    "solution/solve.sh",
    "tests/test.sh",
    "tests/Makefile",
    "tests/trusted/interface_ref.sv",
    "tests/trusted/interface_ref.json",
    "tests/trusted/ppa/config.json",
    "tests/trusted/ppa/scoring.json",
    "tests/trusted/ppa/reference.json",
)

FORBIDDEN_CONTAINER_FILES = (
    "environment/Dockerfile",
    "environment/docker-compose.yaml",
    "environment/docker-compose.yml",
    "tests/Dockerfile",
    "tests/docker-compose.yaml",
    "tests/docker-compose.yml",
)

PUBLIC_SPEC_FORBIDDEN_PATTERNS = (
    r"\btests/trusted\b",
    r"\bgrade_report\.json\b",
    r"\breward\.txt\b",
    r"\breference_fraction\b",
    r"\bcdc-verify\b",
    r"\bSymbiYosys\b",
    r"\bOpenSTA\b",
    r"\biverilog\b",
    r"\$dlatch\b",
)


def parse_toml(text: str) -> dict:
    if tomllib is not None:
        return tomllib.loads(text)
    root: dict = {}
    cur = root
    in_multiline = False
    for raw_line in text.splitlines():
        if in_multiline:
            if "'''" in raw_line or '"""' in raw_line:
                in_multiline = False
            continue
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[[") and line.endswith("]]"):
            cur = {}
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = root
            for part in line[1:-1].strip().split("."):
                cur = cur.setdefault(part.strip(), {})
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if v.startswith(("'''", '"""')) and v.count(v[:3]) == 1:
                in_multiline = True
                cur[k] = "<multiline>"
                continue
            if (v.startswith('"') and v.endswith('"')) or (v.startswith("[") and v.endswith("]")):
                try:
                    cur[k] = json.loads(v)
                    continue
                except json.JSONDecodeError:
                    pass
            if v in ("true", "false"):
                cur[k] = v == "true"
            else:
                try:
                    cur[k] = int(v) if "." not in v else float(v)
                except ValueError:
                    cur[k] = v.strip("'\"")
    return root


def fail(task: str, msg: str) -> str:
    return f"[FAIL] {task}: {msg}"


def find_ndf_cli() -> Path | None:
    hit = shutil.which("ndf")
    return Path(hit) if hit else None


def validate_task_static(task_dir: Path) -> list[str]:
    name = task_dir.name
    errors: list[str] = []

    for rel in REQUIRED_FILES:
        if not (task_dir / rel).is_file():
            errors.append(fail(name, f"missing required file: {rel}"))
    if errors:
        return errors

    for rel in FORBIDDEN_CONTAINER_FILES:
        if (task_dir / rel).exists():
            errors.append(fail(name, f"forbidden file under Harbor prebuilt-image rule: {rel}"))

    for p in task_dir.rglob("*"):
        if p.is_symlink():
            errors.append(fail(name, f"symbolic link forbidden in task package: {p.relative_to(task_dir)}"))
        elif p.is_file():
            with p.open("rb") as fh:
                head = fh.read(4)
            if head == b"\x7fELF" or head in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe") or head[:2] == b"MZ":
                errors.append(
                    fail(
                        name,
                        f"precompiled binary forbidden in task package (install open-source tool in container/PATH): {p.relative_to(task_dir)}",
                    )
                )

    for sh_rel in ("solution/solve.sh", "tests/test.sh"):
        if not os.access(task_dir / sh_rel, os.X_OK):
            errors.append(fail(name, f"{sh_rel} must be executable (chmod +x)"))

    # Ensure either CDC stage (`tests/trusted/cdc`) or clockless QDI stage (`tests/trusted/async_xray`) exists
    has_cdc = (task_dir / "tests/trusted/cdc/run_cdc.py").is_file()
    has_xray = (task_dir / "tests/trusted/async_xray/run_async_xray.py").is_file()
    if not (has_cdc or has_xray):
        errors.append(fail(name, "tests/trusted/ must implement either `cdc/run_cdc.py` or `async_xray/run_async_xray.py`"))

    # Public vs sealed interface parity & empty starter RTL check
    for ext in ("sv", "json"):
        pub = (task_dir / f"environment/public/interface.{ext}").read_bytes()
        ref = (task_dir / f"tests/trusted/interface_ref.{ext}").read_bytes()
        if pub != ref:
            errors.append(fail(name, f"environment/public/interface.{ext} differs from tests/trusted/interface_ref.{ext}"))

    leaked_rtl = [
        p.name for p in (task_dir / "environment/rtl").rglob("*")
        if p.is_file() and p.suffix in {".sv", ".v", ".svh", ".vh"}
    ]
    if leaked_rtl:
        errors.append(fail(name, f"synthesis task environment/rtl/ must not contain RTL files: {leaked_rtl}"))

    sol_rtl_files = [
        p.name for p in (task_dir / "solution/rtl").rglob("*")
        if p.is_file() and p.suffix in {".sv", ".v"}
    ]
    if not sol_rtl_files:
        errors.append(fail(name, "solution/rtl/ contains no .sv/.v golden design files"))

    # Check task.toml
    toml_data = parse_toml((task_dir / "task.toml").read_text(encoding="utf-8"))
    if toml_data.get("schema_version") != "1.4":
        errors.append(fail(name, f"task.toml schema_version must be '1.4', got {toml_data.get('schema_version')!r}"))
    if toml_data.get("artifacts") != ["/work/rtl"]:
        errors.append(fail(name, "task.toml artifacts must be ['/work/rtl']"))
    env_cfg = toml_data.get("environment", {})
    if env_cfg.get("workdir") != "/work" or env_cfg.get("network_mode") != "no-network":
        errors.append(fail(name, "environment must set workdir='/work' and network_mode='no-network'"))
    if not env_cfg.get("docker_image"):
        errors.append(fail(name, "environment.docker_image must be specified"))
    ver_cfg = toml_data.get("verifier", {})
    if ver_cfg.get("environment_mode") != "separate":
        errors.append(fail(name, "verifier.environment_mode must be 'separate'"))
    ver_env = ver_cfg.get("environment", {})
    if ver_env.get("workdir") != "/tests" or ver_env.get("network_mode") != "no-network":
        errors.append(fail(name, "verifier.environment must set workdir='/tests' and network_mode='no-network'"))
    if "docker_image" in ver_env:
        errors.append(fail(name, "verifier.environment must not repeat docker_image"))

    # Check NDF spec line budgets, clause IDs, and anti-leakage
    iface_meta = json.loads((task_dir / "environment/public/interface.json").read_text(encoding="utf-8"))
    n_ports = len(iface_meta.get("ports", []))
    n_params = len(iface_meta.get("parameters", []))
    budgets = {
        "intent.md": 75 + n_ports + n_params,
        "timing.md": 75,
        "functions.md": 95,
        "constraints.md": 55,
    }
    spec_anchors: set[str] = set()
    for fname, max_lines in budgets.items():
        sp = task_dir / "environment/spec" / fname
        txt = sp.read_text(encoding="utf-8")
        line_cnt = len(txt.splitlines())
        if line_cnt > max_lines:
            errors.append(fail(name, f"spec/{fname} has {line_cnt} lines (budget <= {max_lines})"))
        spec_anchors |= set(re.findall(r"\{#([A-Za-z0-9_-]+)\}", txt))
        for pat in PUBLIC_SPEC_FORBIDDEN_PATTERNS:
            m = re.search(pat, txt, flags=re.I)
            if m:
                errors.append(fail(name, f"spec/{fname} leaks forbidden verifier/tool token: {m.group(0)!r}"))

    # Optional `ndf check --root environment`
    ndf_bin = find_ndf_cli()
    if ndf_bin is not None:
        proc = subprocess.run(
            [str(ndf_bin), "check", "--root", str(task_dir / "environment")],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            errors.append(fail(name, f"`ndf check` failed: {(proc.stderr or proc.stdout).strip()[:300]}"))
        else:
            try:
                ndf_doc = json.loads(proc.stdout)
                if not ndf_doc.get("ok") or ndf_doc.get("diagnostics"):
                    errors.append(fail(name, f"`ndf check` reported diagnostics: {ndf_doc.get('diagnostics')}"))
            except json.JSONDecodeError:
                errors.append(fail(name, f"invalid JSON from `ndf check`: {proc.stdout[:200]}"))

    # Check scoring.json & reference.json invariants
    scoring = json.loads((task_dir / "tests/trusted/ppa/scoring.json").read_text(encoding="utf-8"))
    ref_doc = json.loads((task_dir / "tests/trusted/ppa/reference.json").read_text(encoding="utf-8"))

    clause_weights = scoring.get("clause_weights", {})
    if not clause_weights:
        errors.append(fail(name, "scoring.json clause_weights must not be empty"))
    c_sum = sum(float(v) for v in clause_weights.values())
    if not math.isclose(c_sum, 60.0, abs_tol=1e-6) or not math.isclose(float(scoring.get("functional_max_points", 0)), 60.0):
        errors.append(fail(name, f"clause_weights must sum to 60.0, got {c_sum}"))

    missing_clauses = sorted(set(clause_weights.keys()) - spec_anchors)
    if missing_clauses:
        errors.append(fail(name, f"scoring.json clauses missing from public spec anchors: {missing_clauses}"))

    spec_tf_clauses = {a for a in spec_anchors if re.match(r"^[TF]\d+$", a)}
    unscored_clauses = sorted(spec_tf_clauses - set(clause_weights.keys()))
    if unscored_clauses:
        errors.append(fail(name, f"public spec T/F clauses missing from scoring.json: {unscored_clauses}"))

    ppa_weights = scoring.get("ppa_weights", {})
    p_sum = sum(float(v) for v in ppa_weights.values())
    if set(ppa_weights.keys()) != {"area_um2", "perf_time_ns", "power_w"} or not math.isclose(p_sum, 40.0, abs_tol=1e-6):
        errors.append(fail(name, f"ppa_weights must be area_um2/perf_time_ns/power_w summing to 40.0, got {ppa_weights}"))

    if not math.isclose(float(scoring.get("reference_fraction", 0.0)), 0.30, abs_tol=1e-6):
        errors.append(fail(name, "scoring.json reference_fraction must equal 0.30"))
    if not math.isclose(float(scoring.get("oracle_expected_reward", 0.0)), 0.72, abs_tol=1e-6):
        errors.append(fail(name, "scoring.json oracle_expected_reward must equal 0.72"))

    ref_metrics = ref_doc.get("metrics", {})
    for m_key in ("area_um2", "perf_time_ns", "power_w"):
        val = ref_metrics.get(m_key)
        if not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0:
            errors.append(fail(name, f"reference.json metrics.{m_key} must be positive finite, got {val!r}"))

    return errors


def run_live_verifier_check(task_dir: Path) -> list[str]:
    """Run NOP (expected reward 0.0) and Oracle (expected reward 0.72) via tests/test.sh (<= 3 cores)."""
    name = task_dir.name
    errors: list[str] = []
    for mode, exp_reward in (("nop", 0.0), ("oracle", 0.72)):
        with tempfile.TemporaryDirectory(prefix=f"async-validate-{name}-{mode}-") as td:
            td_path = Path(td)
            work_dir = td_path / "work"
            logs_dir = td_path / "logs"
            shutil.copytree(task_dir / "environment", work_dir)
            logs_dir.mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env["WORK_DIR"] = str(work_dir)
            env["VERIFIER_LOGS_DIR"] = str(logs_dir)
            env["PCS_JOBS"] = "3"
            env["QDI_JOBS"] = "3"

            if mode == "oracle":
                s_proc = subprocess.run([str(task_dir / "solution/solve.sh")], cwd=task_dir, env=env, check=False)
                if s_proc.returncode != 0:
                    errors.append(fail(name, f"solution/solve.sh exited with {s_proc.returncode}"))
                    continue

            proc = subprocess.run(
                [str(task_dir / "tests/test.sh")],
                cwd=task_dir / "tests",
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            reward_file = logs_dir / "reward.txt"
            grade_file = logs_dir / "grade_report.json"
            if proc.returncode != 0 or not reward_file.is_file() or not grade_file.is_file():
                errors.append(fail(name, f"live `{mode}` verifier run failed (rc={proc.returncode})"))
                continue

            reward = float(reward_file.read_text(encoding="utf-8").strip())
            grade = json.loads(grade_file.read_text(encoding="utf-8"))
            if mode == "nop":
                if reward != 0.0 or grade.get("score", {}).get("hard_gates_passed", True):
                    errors.append(fail(name, f"live NOP expected reward=0.0 & hard-gate fail, got reward={reward}"))
            else:
                # Allow slight STA/timing variance across host tool versions while requiring 60/60 functional & PPA eligibility
                sc = grade.get("score", {})
                if not (
                    sc.get("hard_gates_passed") is True
                    and math.isclose(float(sc.get("functional_points", -1.0)), 60.0, abs_tol=1e-4)
                    and sc.get("ppa_eligible") is True
                    and math.isclose(reward, exp_reward, abs_tol=0.03)
                ):
                    errors.append(
                        fail(name, f"live Oracle expected ~0.72 (60.0 func + ~12.0 ppa), got reward={reward}, score={sc}")
                    )
                else:
                    print(f"  [LIVE-PASS] {name} ({mode}): reward={reward:.4f}")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate Async RTL Benchmark Harbor 1.4 + NDF 0.2 tasks.")
    ap.add_argument(
        "--tasks-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "tasks",
        help="Directory containing task subdirectories (default: ../tasks)",
    )
    ap.add_argument("--task", default=None, help="Validate only a single task directory name")
    ap.add_argument(
        "--run-verifier",
        action="store_true",
        help="Also run live end-to-end NOP and Oracle checks via tests/test.sh (requires local EDA tools)",
    )
    args = ap.parse_args()

    targets = [args.tasks_dir / args.task] if args.task else sorted(p for p in args.tasks_dir.iterdir() if p.is_dir())
    if not targets:
        print(f"No task directories found in {args.tasks_dir}", file=sys.stderr)
        return 1

    ndf_bin = find_ndf_cli()
    print(f"NDF compiler check: {'enabled (' + str(ndf_bin) + ')' if ndf_bin else 'skipped (ndf CLI not found)'}")

    all_errors: list[str] = []
    for td in targets:
        errs = validate_task_static(td)
        if not errs and args.run_verifier:
            errs.extend(run_live_verifier_check(td))
        if errs:
            all_errors.extend(errs)
        else:
            print(f"[PASS] {td.name}")

    if all_errors:
        for e in all_errors:
            print(e, file=sys.stderr)
        print(f"\nValidation FAILED with {len(all_errors)} error(s).", file=sys.stderr)
        return 1

    print(f"\nAll {len(targets)} task(s) passed validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
