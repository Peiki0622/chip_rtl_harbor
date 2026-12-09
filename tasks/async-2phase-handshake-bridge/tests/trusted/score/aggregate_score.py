"""Stage `score`: compute 60-point coupled Functional/CDC + 40-point gated SKY130HD PPA score."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.report_io import (  # noqa: E402
    ALL_REQUIRED_FEATURES,
    HARD_GATE_FEATURES,
    STAGE_ORDER,
    hard_gates_passed,
    trusted_dir,
    verifier_logs_dir,
    write_stage_report,
)

STAGE = "score"
_INDEX_RE = re.compile(r"\[\d+\]")


def _positive_finite(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"invalid positive metric {label}: {val!r}")
    return float(val)


def _norm_sig(val: Any) -> str:
    s = str(val or "").strip().lstrip("\\")
    return _INDEX_RE.sub("", s)


def _compute_cdc_formal_safety(
    logs: Path,
    policy: dict[str, Any],
    cdc_doc: dict[str, Any],
    formal_doc: dict[str, Any],
) -> dict[str, Any]:
    cfg = policy.get("cdc_safety_coupling") or {}
    floor_frac = float(cfg.get("floor_fraction", 0.50))
    decay_lambda = float(cfg.get("decay_lambda", 0.25))
    severe_w = float(cfg.get("severe_weight", 3.0))
    medium_w = float(cfg.get("medium_weight", 1.5))
    formal_fail_w = float(cfg.get("formal_fail_weight", 3.0))
    medium_rules = {
        str(r).upper()
        for r in cfg.get("medium_rules", ["CDC-003", "RDC-001", "RDC-002", "RDC-003", "RDC-004"])
    }

    groups: dict[tuple[str, ...], float] = {}
    cdc_report_path = logs / "cdc_report.json"
    if cdc_report_path.is_file():
        try:
            rep = json.loads(cdc_report_path.read_text(encoding="utf-8"))
        except Exception:
            rep = {}
        for f in rep.get("findings") or []:
            if str(f.get("severity", "")).lower() != "error":
                continue
            code = str(f.get("code", "CDC-ERR")).upper()
            src_dom = str(f.get("src_domain") or "")
            dst_dom = str(f.get("dst_domain") or "")
            src_sig = _norm_sig(f.get("source"))
            dst_sig = _norm_sig(f.get("sink"))
            if code.startswith("RDC-"):
                key: tuple[str, ...] = (code, src_dom, dst_dom)
            else:
                key = (code, src_dom, dst_dom, src_sig, dst_sig)
            w = medium_w if code in medium_rules else severe_w
            groups[key] = max(groups.get(key, 0.0), w)

    cdc_status = str(cdc_doc.get("status", "skip"))
    cdc_pts = [pt for pt in cdc_doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
    cdc_ok = cdc_status == "pass" and bool(cdc_pts) and all(pt.get("result") == "pass" for pt in cdc_pts)

    formal_status = str(formal_doc.get("status", "skip"))
    formal_syn_pts = [pt for pt in formal_doc.get("points", []) if pt.get("feature") in HARD_GATE_FEATURES]
    formal_syn_ok = (
        formal_status not in ("skip", "error")
        and bool(formal_syn_pts)
        and all(pt.get("result") == "pass" for pt in formal_syn_pts)
    )

    if not cdc_ok and not groups:
        groups[("CDC-STAGE-FAIL", "", "")] = severe_w

    if not formal_syn_ok:
        bad_formal = [str(pt.get("id", "FORMAL")) for pt in formal_syn_pts if pt.get("result") != "pass"]
        for fid in (bad_formal or ["FORMAL-STAGE-FAIL"]):
            groups[("FORMAL", fid)] = formal_fail_w

    total_w = round(sum(groups.values()), 6)
    cdc_formal_passed = bool(cdc_ok and formal_syn_ok and total_w == 0.0)
    safety_ratio = 1.0 if cdc_formal_passed else math.exp(-decay_lambda * total_w)
    multiplier = floor_frac + (1.0 - floor_frac) * safety_ratio

    return {
        "cdc_passed": cdc_ok,
        "formal_cdc_passed": formal_syn_ok,
        "cdc_formal_passed": cdc_formal_passed,
        "cdc_safety_ratio": round(safety_ratio, 6),
        "cdc_multiplier": round(multiplier, 6),
        "cdc_weighted_penalty": total_w,
        "cdc_violation_groups": len(groups),
        "cdc_violation_group_summary": [
            {"key": "|".join(k), "weight": w}
            for k, w in sorted(groups.items())[:40]
        ],
    }


def run(logs: Path) -> int:
    ppa_dir = trusted_dir() / "ppa"
    policy = json.loads((ppa_dir / "scoring.json").read_text(encoding="utf-8"))
    ref_path = ppa_dir / "reference.json"
    ref_doc = json.loads(ref_path.read_text(encoding="utf-8")) if ref_path.is_file() else None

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

    gates_ok, gates_reason = hard_gates_passed(logs)
    cdc_safety = _compute_cdc_formal_safety(
        logs,
        policy,
        stage_by_name.get("cdc", {}),
        stage_by_name.get("formal", {}),
    )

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

    func_max = float(policy["functional_max_points"])
    functional_raw_points = round(min(func_max, max(0.0, raw_func_pts)), 6) if gates_ok else 0.0
    functional_ratio = round(functional_raw_points / func_max, 6) if func_max > 0.0 else 0.0
    functional_points = (
        round(min(func_max, max(0.0, functional_raw_points * cdc_safety["cdc_multiplier"])), 6)
        if gates_ok
        else 0.0
    )
    all_func_clauses_pass = gates_ok and all(v["all_pass"] for v in clause_scores.values())
    cdc_formal_passed = bool(gates_ok and cdc_safety["cdc_formal_passed"])

    ppa_doc = stage_by_name.get("ppa", {})
    ppa_status = ppa_doc.get("status", "skip")
    ppa_metrics = ppa_doc.get("metrics", {})
    ppa_eligible = bool(all_func_clauses_pass and cdc_formal_passed and ppa_status == "pass")

    ppa_weights: dict[str, float] = {k: float(v) for k, v in policy["ppa_weights"].items()}
    ref_frac = float(policy["reference_fraction"])
    ppa_breakdown: dict[str, dict[str, Any]] = {}
    raw_ppa_pts = 0.0

    if ppa_eligible and ref_doc is None:
        raise FileNotFoundError(f"missing calibrated PPA reference: {ref_path}")

    for m_name, w in ppa_weights.items():
        ref_v = _positive_finite(ref_doc["metrics"][m_name], f"reference.{m_name}") if ref_doc is not None else None
        cand_raw = ppa_metrics.get(m_name)
        if ppa_eligible and ref_v is not None:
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
            "functional_raw_points": functional_raw_points,
            "functional_ratio": functional_ratio,
            "functional_points": functional_points,
            "functional_max_points": func_max,
            "all_functional_passed": all_func_clauses_pass,
            "cdc_formal_passed": cdc_formal_passed,
            "cdc_safety_ratio": cdc_safety["cdc_safety_ratio"],
            "cdc_multiplier": cdc_safety["cdc_multiplier"],
            "cdc_weighted_penalty": cdc_safety["cdc_weighted_penalty"],
            "cdc_violation_groups": cdc_safety["cdc_violation_groups"],
            "ppa_eligible": ppa_eligible,
            "ppa_points": ppa_points,
            "ppa_max_points": float(policy["ppa_max_points"]),
            "total_points": total_points,
            "reward": reward,
        },
        "cdc_safety": cdc_safety,
        "clause_scores": clause_scores,
        "ppa_breakdown": ppa_breakdown,
        "ppa_metrics": ppa_metrics,
        "stage_status": {d["stage"]: {"status": d.get("status", "skip"), "reason": d.get("reason", "")} for d in stages},
        "features_without_points": missing,
        "features_with_failures": failing,
        "covered_features": f"{len(ALL_REQUIRED_FEATURES) - len(missing)}/{len(ALL_REQUIRED_FEATURES)}",
        "non_pass_points": [
            {
                "id": p["id"],
                "feature": p["feature"],
                "subcheck": p.get("subcheck", ""),
                "result": p["result"],
                "detail": p.get("detail", "")[:600],
            }
            for p in pts_all if p.get("result") != "pass"
        ][:80],
    }
    (logs / "grade_report.json").write_text(json.dumps(grade, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (logs / "reward.json").write_text(json.dumps({"reward": reward}) + "\n", encoding="utf-8")
    (logs / "reward.txt").write_text(f"{reward:.6f}\n", encoding="utf-8")

    summary_reason = (
        f"reward={reward:.4f} (total={total_points:.2f}/100: base={functional_points:.2f}/60 "
        f"[raw_func={functional_raw_points:.2f}/60 * cdc_mult={cdc_safety['cdc_multiplier']:.3f}], "
        f"ppa={ppa_points:.2f}/40, gates_ok={gates_ok}, cdc_ok={cdc_formal_passed}, ppa_eligible={ppa_eligible})"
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
