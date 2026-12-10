#!/usr/bin/env python3
"""Unified pre-delivery validator for Chip Harbor Benchmark tasks (Digital RTL & Analog IC).

Requires only the Python 3.10+ standard library (automatically runs `ndf check` on Digital
RTL tasks if the `ndf` CLI is available on `PATH`).

Supported task profiles under `tasks/<task-id>/`:
1. Digital RTL (`environment/ndf.yaml`, Harbor 1.4 + NDF 0.2):
   - Prebuilt multi-arch EDA image (`docker/Dockerfile`), no per-task `Dockerfile` in `environment/` or `tests/`.
   - `environment/public/interface.{sv,json}` byte-identical to `tests/trusted/interface_ref.{sv,json}`.
   - Empty starter `environment/rtl/` (only `filelist.f`), golden RTL in `solution/rtl/`.
   - NDF 0.2 line budgets, 1:1 `Txx`/`Fxx` clause weights (`60 + 40 = 100`), `ndf check`, anti-leak scan.
   - Optional `--run-verifier` runs isolated `NOP` (`0.0`) + `Oracle` (`~0.72`) via `tests/test.sh` (`<= 3` cores).
2. Analog / Mixed-Signal IC (`environment/starter/`, Harbor 1.3 + SPICE/Xyce/VACASK/ngspice):
   - Digest-pinned (`@sha256:...`) `environment/Dockerfile` and `tests/Dockerfile`.
   - `task.toml` (`schema_version = "1.3"`, `artifacts = ["/app/circuit.spi" | "/app/circuit.sim"]`,
     `workdir = "/app"`, `no-network`, `environment_mode = "separate"`, `agent` user).
   - `environment/starter/spec/README.md`, non-leaking starter netlist vs `solution/circuit.{spi,sim}`.
   - `tests/verify.py`, `tests/test.sh` uniform grading-budget guard, `tests/benches/`, `tests/mutants/` (`>= 5`),
     `tests/alts/` (`>= 1`), and Python syntax compilation check.

Common rules enforced on every task:
- No symbolic links anywhere inside `tasks/<task-id>/`.
- No precompiled executable/library binaries (`ELF`, `Mach-O`, `PE`) inside `tasks/<task-id>/`.
- Executable `solution/solve.sh` and `tests/test.sh`.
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

RTL_REQUIRED_FILES = (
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

RTL_FORBIDDEN_CONTAINER_FILES = (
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

ANALOG_REQUIRED_FILES = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "environment/starter/spec/README.md",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/verify.py",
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


def detect_task_kind(task_dir: Path) -> str:
    if (task_dir / "environment/ndf.yaml").is_file():
        return "digital-rtl"
    if (task_dir / "environment/starter").is_dir():
        return "analog-ic"
    return "unknown"


def validate_common_filesystem(task_dir: Path) -> list[str]:
    name = task_dir.name
    errors: list[str] = []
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
            elif p.suffix == ".py":
                try:
                    compile(p.read_bytes(), str(p), "exec")
                except SyntaxError as exc:
                    errors.append(fail(name, f"Python syntax error in {p.relative_to(task_dir)}:{exc.lineno}: {exc.msg}"))
    for sh_rel in ("solution/solve.sh", "tests/test.sh"):
        sh_p = task_dir / sh_rel
        if sh_p.is_file() and not os.access(sh_p, os.X_OK):
            errors.append(fail(name, f"{sh_rel} must be executable (chmod +x)"))
    return errors


def validate_rtl_task_static(task_dir: Path) -> list[str]:
    name = task_dir.name
    errors: list[str] = []

    for rel in RTL_REQUIRED_FILES:
        if not (task_dir / rel).is_file():
            errors.append(fail(name, f"missing required file: {rel}"))
    if errors:
        return errors

    errors.extend(validate_common_filesystem(task_dir))

    for rel in RTL_FORBIDDEN_CONTAINER_FILES:
        if (task_dir / rel).exists():
            errors.append(fail(name, f"forbidden file under Harbor prebuilt-image rule: {rel}"))

    has_cdc = (task_dir / "tests/trusted/cdc/run_cdc.py").is_file()
    has_xray = (task_dir / "tests/trusted/async_xray/run_async_xray.py").is_file()
    if not (has_cdc or has_xray):
        errors.append(fail(name, "tests/trusted/ must implement either `cdc/run_cdc.py` or `async_xray/run_async_xray.py`"))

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


def validate_analog_task_static(task_dir: Path) -> list[str]:
    name = task_dir.name
    errors: list[str] = []

    for rel in ANALOG_REQUIRED_FILES:
        if not (task_dir / rel).is_file():
            errors.append(fail(name, f"missing required analog file: {rel}"))
    if errors:
        return errors

    errors.extend(validate_common_filesystem(task_dir))

    toml_data = parse_toml((task_dir / "task.toml").read_text(encoding="utf-8"))
    if toml_data.get("schema_version") != "1.3":
        errors.append(fail(name, f"analog task.toml schema_version must be '1.3', got {toml_data.get('schema_version')!r}"))

    artifacts = toml_data.get("artifacts")
    if artifacts not in (["/app/circuit.spi"], ["/app/circuit.sim"]):
        errors.append(fail(name, f"analog task.toml artifacts must be ['/app/circuit.spi'] or ['/app/circuit.sim'], got {artifacts!r}"))
        art_name = "circuit.spi"
    else:
        art_name = Path(artifacts[0]).name

    agent_cfg = toml_data.get("agent", {})
    if agent_cfg.get("user") != "agent":
        errors.append(fail(name, f"analog task.toml [agent].user must be 'agent', got {agent_cfg.get('user')!r}"))

    env_cfg = toml_data.get("environment", {})
    if env_cfg.get("workdir") != "/app" or env_cfg.get("network_mode") != "no-network":
        errors.append(fail(name, "analog [environment] must set workdir='/app' and network_mode='no-network'"))

    ver_cfg = toml_data.get("verifier", {})
    if ver_cfg.get("environment_mode") != "separate":
        errors.append(fail(name, "analog [verifier].environment_mode must be 'separate'"))
    ver_env = ver_cfg.get("environment", {})
    if ver_env.get("network_mode") != "no-network":
        errors.append(fail(name, "analog [verifier.environment].network_mode must be 'no-network'"))

    for df_rel in ("environment/Dockerfile", "tests/Dockerfile"):
        df_txt = (task_dir / df_rel).read_text(encoding="utf-8")
        from_lines = [ln.strip() for ln in df_txt.splitlines() if ln.strip().upper().startswith("FROM ")]
        if not from_lines or not all("@sha256:" in ln for ln in from_lines):
            errors.append(fail(name, f"{df_rel} must pin FROM image by immutable @sha256 digest"))

    starter_ckt = task_dir / "environment/starter" / art_name
    sol_ckt = task_dir / "solution" / art_name
    if not starter_ckt.is_file():
        errors.append(fail(name, f"missing starter netlist: environment/starter/{art_name}"))
    if not sol_ckt.is_file():
        errors.append(fail(name, f"missing reference netlist: solution/{art_name}"))
    if starter_ckt.is_file() and sol_ckt.is_file() and starter_ckt.read_bytes() == sol_ckt.read_bytes():
        errors.append(fail(name, f"environment/starter/{art_name} must not leak identical reference solution"))

    test_sh_txt = (task_dir / "tests/test.sh").read_text(encoding="utf-8")
    if "ADB_GRADING_BUDGET_ACTIVE" not in test_sh_txt:
        errors.append(fail(name, "tests/test.sh missing uniform ADB_GRADING_BUDGET_ACTIVE grading-budget guard"))

    benches = [p for p in (task_dir / "tests/benches").glob("*") if p.is_file()] if (task_dir / "tests/benches").is_dir() else []
    if not benches:
        errors.append(fail(name, "tests/benches/ must contain at least 1 hidden testbench"))

    netlist_exts = {".spi", ".sim", ".cir"}
    mutants = (
        [p for p in (task_dir / "tests/mutants").iterdir() if p.is_file() and p.suffix in netlist_exts]
        if (task_dir / "tests/mutants").is_dir()
        else []
    )
    if len(mutants) < 5:
        errors.append(fail(name, f"tests/mutants/ must contain >= 5 mutant netlists, got {len(mutants)}"))

    alts = (
        [p for p in (task_dir / "tests/alts").iterdir() if p.is_file() and p.suffix in netlist_exts]
        if (task_dir / "tests/alts").is_dir()
        else []
    )
    if len(alts) < 1:
        errors.append(fail(name, "tests/alts/ must contain >= 1 alternative topology netlist"))

    return errors


def validate_task_static(task_dir: Path) -> tuple[str, list[str]]:
    kind = detect_task_kind(task_dir)
    if kind == "digital-rtl":
        return kind, validate_rtl_task_static(task_dir)
    if kind == "analog-ic":
        return kind, validate_analog_task_static(task_dir)
    return kind, [fail(task_dir.name, "unrecognized task layout (expected `environment/ndf.yaml` or `environment/starter/`)")]


def run_live_verifier_check(task_dir: Path, kind: str) -> list[str]:
    """Run NOP (expected reward 0.0) and Oracle (expected reward 0.72) via tests/test.sh (<= 3 cores) on RTL tasks."""
    name = task_dir.name
    if kind == "analog-ic":
        print(f"  [LIVE-SKIP] {name}: analog task executes inside its digest-pinned simulator container (`harbor run --agent oracle/nop --path tasks/{name}`)")
        return []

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
    ap = argparse.ArgumentParser(description="Validate Chip Harbor Benchmark tasks (Digital RTL & Analog IC).")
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
        help="Also run live end-to-end NOP and Oracle checks via tests/test.sh on Digital RTL tasks",
    )
    args = ap.parse_args()

    targets = [args.tasks_dir / args.task] if args.task else sorted(p for p in args.tasks_dir.iterdir() if p.is_dir())
    if not targets:
        print(f"No task directories found in {args.tasks_dir}", file=sys.stderr)
        return 1

    ndf_bin = find_ndf_cli()
    print(f"NDF compiler check (for Digital RTL tasks): {'enabled (' + str(ndf_bin) + ')' if ndf_bin else 'skipped (ndf CLI not found)'}")

    all_errors: list[str] = []
    for td in targets:
        kind, errs = validate_task_static(td)
        if not errs and args.run_verifier:
            errs.extend(run_live_verifier_check(td, kind))
        if errs:
            all_errors.extend(errs)
        else:
            print(f"[PASS] {td.name} ({kind})")

    if all_errors:
        for e in all_errors:
            print(e, file=sys.stderr)
        print(f"\nValidation FAILED with {len(all_errors)} error(s).", file=sys.stderr)
        return 1

    print(f"\nAll {len(targets)} task(s) passed validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
