"""Canonical JSON schema helpers for stage outputs, hard gates, and per-clause test points."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

HARD_GATE_FEATURES: tuple[str, ...] = (
    "QDI-IFACE-001",
    "SYN-001",
    "SYN-002",
)

FUNCTIONAL_FEATURES: tuple[str, ...] = (
    *(f"T{i:02d}" for i in range(1, 7)),
    *(f"F{i:02d}" for i in range(1, 9)),
)

ALL_REQUIRED_FEATURES: tuple[str, ...] = (
    *HARD_GATE_FEATURES,
    *FUNCTIONAL_FEATURES,
)

SUBCHECK_TO_CLAUSE: dict[str, str] = {f: f for f in ALL_REQUIRED_FEATURES}

STAGE_ORDER: tuple[str, ...] = (
    "env",
    "check",
    "async_xray",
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


def hard_gates_passed(logs_dir: Path) -> tuple[bool, str]:
    """Check whole-task hard gates (`env` + `QDI-IFACE-001`, `SYN-001`, `SYN-002` across check/async_xray)."""
    out_dir = logs_dir / "stage_reports"
    env_p = out_dir / "env.json"
    if not env_p.is_file() or json.loads(env_p.read_text(encoding="utf-8")).get("status") != "pass":
        return False, "stage `env` did not pass"
    for st in ("check", "async_xray"):
        p = out_dir / f"{st}.json"
        if not p.is_file():
            return False, f"prior stage `{st}` did not produce a report"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("status") in ("skip", "error"):
            return False, f"prior stage `{st}` status is {doc.get('status')}"
        pts = [pt for pt in doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
        if not pts:
            return False, f"stage `{st}` produced no hard-gate points"
        bad = [pt["id"] for pt in pts if pt.get("result") != "pass"]
        if bad:
            return False, f"hard gate failed in `{st}`: {', '.join(bad)}"
    return True, "ok"


def all_functional_passed(logs_dir: Path) -> tuple[bool, str]:
    """PPA eligibility check: requires all hard gates AND 100% of functional stages & points to pass."""
    ok, why = hard_gates_passed(logs_dir)
    if not ok:
        return False, why
    out_dir = logs_dir / "stage_reports"
    seen_features: set[str] = set()
    for st in ("check", "async_xray", "formal", "sim_xz", "sim_verilator"):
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
