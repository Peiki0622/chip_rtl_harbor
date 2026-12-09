"""Stage `score`: compute 60-point Functional + 40-point gated SKY130HD PPA score."""

from __future__ import annotations

import argparse
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.report_io import (  # noqa: E402
    ALL_REQUIRED_FEATURES,
    STAGE_ORDER,
    hard_gates_passed,
    trusted_dir,
    verifier_logs_dir,
    write_stage_report,
)

STAGE = "score"


def _positive_finite(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"invalid positive metric {label}: {val!r}")
    return float(val)


def run(logs: Path) -> int:
    ppa_dir = trusted_dir() / "ppa"
    policy = json.loads((ppa_dir / "scoring.json").read_text(encoding="utf-8"))
    ref_doc = json.loads((ppa_dir / "reference.json").read_text(encoding="utf-8"))

    stages_dir = logs / "stage_reports"
    stages: list[dict[str, Any]] = []
    stage_by_name: dict[str, dict[str, Any]] = {}
    for s in STAGE_ORDER:
        p = stages_dir / f"{s}.json"
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {
            "stage": s, "status": "skip", "reason": "not run", "points": [], "metrics": {}
        }
        stages.append(doc)
        stage_by_name[s] = doc
    (logs / "stages.json").write_text(json.dumps(stages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    err_stages = [d["stage"] for d in stages if d.get("status") == "error"]
    if err_stages:
        raise RuntimeError(f"evaluator stage error in: {', '.join(err_stages)}")

    pts_all: list[dict[str, Any]] = [p for d in stages for p in d.get("points", [])]
    by_feat: dict[str, list[dict[str, Any]]] = {f: [] for f in ALL_REQUIRED_FEATURES}
    for p in pts_all:
        by_feat.setdefault(str(p.get("feature", "?")), []).append(p)

    cov = {
        f: {
            "points": len(pts),
            "passed": sum(1 for p in pts if p.get("result") == "pass"),
            "all_pass": bool(pts) and all(p.get("result") == "pass" for p in pts),
        }
        for f, pts in by_feat.items()
    }

    # 1. Whole-task Hard Gates (`QDI-IFACE-001`, `SYN-001`, `SYN-002` across check/async_xray)
    gates_ok, gates_reason = hard_gates_passed(logs)

    # 2. Per-Clause Functional Score (up to 60.0 points; all-or-nothing within each clause)
    clause_weights: dict[str, float] = {k: float(v) for k, v in policy["clause_weights"].items()}
    clause_scores: dict[str, dict[str, Any]] = {}
    raw_func_pts = 0.0
    for cid, w in clause_weights.items():
        c_info = cov.get(cid, {"points": 0, "passed": 0, "all_pass": False})
        passed = bool(gates_ok and c_info["all_pass"])
        earned = w if passed else 0.0
        raw_func_pts += earned
        clause_scores[cid] = {
            "weight": w,
            "passed_points": c_info["passed"],
            "total_points": c_info["points"],
            "all_pass": passed,
            "earned": round(earned, 6),
        }

    functional_points = round(min(float(policy["functional_max_points"]), max(0.0, raw_func_pts)), 6) if gates_ok else 0.0
    all_func_clauses_pass = gates_ok and all(v["all_pass"] for v in clause_scores.values())

    # 3. Gated PPA Score (up to 40.0 points; eligible iff all functional clauses pass AND PPA stage passed)
    ppa_doc = stage_by_name.get("ppa", {})
    ppa_status = ppa_doc.get("status", "skip")
    ppa_metrics = ppa_doc.get("metrics", {})
    ppa_eligible = bool(all_func_clauses_pass and ppa_status == "pass")

    ppa_weights: dict[str, float] = {k: float(v) for k, v in policy["ppa_weights"].items()}
    ref_frac = float(policy["reference_fraction"])
    ppa_breakdown: dict[str, dict[str, Any]] = {}
    raw_ppa_pts = 0.0

    for m_name, w in ppa_weights.items():
        ref_v = _positive_finite(ref_doc["metrics"][m_name], f"reference.{m_name}")
        cand_raw = ppa_metrics.get(m_name)
        if ppa_eligible:
            cand_v = _positive_finite(cand_raw, f"candidate.{m_name}")
            norm = min(1.0, max(0.0, ref_frac * ref_v / cand_v))
            earned = w * norm
        else:
            cand_v = float(cand_raw) if isinstance(cand_raw, (int, float)) and math.isfinite(cand_raw) else None
            norm = 0.0
            earned = 0.0
        raw_ppa_pts += earned
        ppa_breakdown[m_name] = {
            "weight": w,
            "reference": ref_v,
            "candidate": cand_v,
            "normalized": round(norm, 6),
            "earned": round(earned, 6),
        }

    ppa_points = round(min(float(policy["ppa_max_points"]), max(0.0, raw_ppa_pts)), 6) if ppa_eligible else 0.0
    total_points = round(min(100.0, max(0.0, functional_points + ppa_points)), 6)
    reward = round(min(1.0, max(0.0, total_points / 100.0)), 6)

    missing = [f for f in ALL_REQUIRED_FEATURES if cov[f]["points"] == 0]
    failing = [f for f in ALL_REQUIRED_FEATURES if cov[f]["points"] and not cov[f]["all_pass"]]

    (logs / "points.json").write_text(
        json.dumps({"points": pts_all, "feature_coverage": cov, "clause_scores": clause_scores}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    grade = {
        "reward": reward,
        "score": {
            "hard_gates_passed": gates_ok,
            "hard_gates_reason": gates_reason,
            "functional_points": functional_points,
            "functional_max_points": float(policy["functional_max_points"]),
            "all_functional_passed": all_func_clauses_pass,
            "ppa_eligible": ppa_eligible,
            "ppa_points": ppa_points,
            "ppa_max_points": float(policy["ppa_max_points"]),
            "total_points": total_points,
            "reward": reward,
        },
        "clause_scores": clause_scores,
        "ppa_breakdown": ppa_breakdown,
        "ppa_metrics": ppa_metrics,
        "stage_status": {d["stage"]: {"status": d.get("status", "skip"), "reason": d.get("reason", "")} for d in stages},
        "features_without_points": missing,
        "features_with_failures": failing,
        "covered_features": f"{len(ALL_REQUIRED_FEATURES) - len(missing)}/{len(ALL_REQUIRED_FEATURES)}",
        "non_pass_points": [
            {"id": p["id"], "feature": p["feature"], "subcheck": p.get("subcheck", ""), "result": p["result"],
             "detail": p.get("detail", "")[:600]}
            for p in pts_all if p.get("result") != "pass"
        ][:80],
    }
    (logs / "grade_report.json").write_text(json.dumps(grade, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (logs / "reward.json").write_text(json.dumps({"reward": reward}) + "\n", encoding="utf-8")
    (logs / "reward.txt").write_text(f"{reward:.6f}\n", encoding="utf-8")

    summary_reason = (
        f"reward={reward:.4f} (total={total_points:.2f}/100: func={functional_points:.2f}/60, "
        f"ppa={ppa_points:.2f}/40, gates_ok={gates_ok}, ppa_eligible={ppa_eligible})"
    )
    write_stage_report(logs, stage=STAGE, status="pass", reason=summary_reason)
    print(f"[{STAGE}] {summary_reason}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None, help="accepted for a uniform stage CLI; unused")
    ap.add_argument("--logs-dir", type=Path, default=None)
    a = ap.parse_args()
    logs = (a.logs_dir or verifier_logs_dir()).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    try:
        return run(logs)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        (logs / "reward.txt").write_text("0.0\n", encoding="utf-8")
        (logs / "reward.json").write_text('{"reward": 0.0}\n', encoding="utf-8")
        write_stage_report(logs, stage=STAGE, status="error", reason=f"evaluator crash: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
