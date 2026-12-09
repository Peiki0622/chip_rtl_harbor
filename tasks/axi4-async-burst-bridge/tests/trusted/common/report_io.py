"""Canonical JSON schema helpers for stage outputs, hard gates, and per-clause test points."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

HARD_GATE_FEATURES: tuple[str, ...] = ('IFACE-001', 'SYN-001', 'SYN-002')

FUNCTIONAL_FEATURES: tuple[str, ...] = ('T01', 'T02', 'T03', 'T04', 'T05', 'T06', 'T07', 'F01', 'F02', 'F03', 'F04', 'F05', 'F06', 'F07', 'F08', 'F09', 'F10', 'F11', 'F12', 'F13', 'F14', 'F15', 'F16')

ALL_REQUIRED_FEATURES: tuple[str, ...] = (
    *HARD_GATE_FEATURES,
    *FUNCTIONAL_FEATURES,
)

SUBCHECK_TO_CLAUSE: dict[str, str] = {f: f for f in ALL_REQUIRED_FEATURES}

STAGE_ORDER: tuple[str, ...] = (
    "env",
    "check",
    "cdc",
    "formal",
    "sim_xz",
    "sim_verilator",
    "ppa",
)


def verifier_logs_dir() -> Path:
    d = Path(os.environ.get("VERIFIER_LOGS_DIR", "/logs/verifier")).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def work_dir() -> Path:
    return Path(os.environ.get("WORK_DIR", "/work")).resolve()


def trusted_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def make_point(point_id: str, feature: str, result: str, detail: str = "") -> dict[str, Any]:
    if result not in ("pass", "fail", "skip", "error"):
        raise ValueError(f"invalid point result: {result}")
    clause = SUBCHECK_TO_CLAUSE.get(feature)
    if clause is None or clause not in ALL_REQUIRED_FEATURES:
        raise ValueError(f"unknown subcheck / NDF feature ID: {feature}")
    return {
        "id": point_id,
        "feature": clause,
        "subcheck": feature,
        "result": result,
        "detail": detail,
    }


def write_stage_report(
    logs_dir: Path,
    *,
    stage: str,
    status: str,
    reason: str,
    points: list[dict[str, Any]] | None = None,
    metrics: dict[str, Any] | None = None,
) -> Path:
    if status not in ("pass", "fail", "skip", "error"):
        raise ValueError(f"invalid stage status: {status}")
    out_dir = logs_dir / "stage_reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{stage}.json"
    payload = {
        "stage": stage,
        "status": status,
        "reason": reason,
        "points": points or [],
        "metrics": metrics or {},
    }
    dst.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dst


def prior_stages_passed(logs_dir: Path, required_prior: tuple[str, ...]) -> tuple[bool, str]:
    out_dir = logs_dir / "stage_reports"
    for st in required_prior:
        p = out_dir / f"{st}.json"
        if not p.is_file():
            return False, f"prior stage `{st}` did not produce a report"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("status") != "pass":
            return False, f"prior stage `{st}` status is {doc.get('status')}"
    return True, "ok"


def hard_gates_passed(logs_dir: Path) -> tuple[bool, str]:
    """Check whole-task 0-score hard gates (`env` + `check`: filelist, interface, syntax/anti-cheat).

    CDC/RDC (`cdc`) and CDC formal proofs (`formal`) are evaluated continuously as a coupled
    safety multiplier on the 60-point base score and strictly gate the 40-point PPA bonus,
    rather than collapsing partial/functional RL rollouts to 0.0.
    """
    out_dir = logs_dir / "stage_reports"
    env_p = out_dir / "env.json"
    if not env_p.is_file() or json.loads(env_p.read_text(encoding="utf-8")).get("status") != "pass":
        return False, "stage `env` did not pass"
    chk_p = out_dir / "check.json"
    if not chk_p.is_file():
        return False, "prior stage `check` did not produce a report"
    doc = json.loads(chk_p.read_text(encoding="utf-8"))
    if doc.get("status") in ("skip", "error"):
        return False, f"prior stage `check` status is {doc.get('status')}"
    pts = [pt for pt in doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
    if not pts:
        return False, "stage `check` produced no hard-gate points"
    bad = [pt["id"] for pt in pts if pt.get("result") != "pass"]
    if bad:
        return False, f"hard gate failed in `check`: {', '.join(bad)}"
    return True, "ok"


def all_functional_passed(logs_dir: Path) -> tuple[bool, str]:
    """PPA eligibility check: requires all hard gates AND 100% of functional stages & points to pass."""
    ok, why = hard_gates_passed(logs_dir)
    if not ok:
        return False, why
    out_dir = logs_dir / "stage_reports"
    seen_features: set[str] = set()
    for st in ("check", "cdc", "formal", "sim_xz", "sim_verilator"):
        p = out_dir / f"{st}.json"
        if not p.is_file():
            return False, f"stage `{st}` report missing"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("status") != "pass":
            return False, f"stage `{st}` status is {doc.get('status')}"
        for pt in doc.get("points", []):
            if pt.get("result") != "pass":
                return False, f"point `{pt.get('id')}` ({pt.get('feature')}) failed"
            seen_features.add(str(pt.get("feature")))
    missing = [f for f in ALL_REQUIRED_FEATURES if f not in seen_features]
    if missing:
        return False, f"missing required features: {', '.join(missing)}"
    return True, "ok"
