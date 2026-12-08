"""Bounded smoke checks for the Phase S serving artifact and fresh B2 batch."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
NEW = "models/reconguard_a2_realistic_seed42_ngram_v1.joblib"
OLD = "models/reconlens_phase4_final.joblib"
SCENARIOS = ("clean-settlement", "structural-splits", "discrepancies-exceptions", "balanced-portfolio")


def demo_worker() -> None:
    os.environ["RECONLENS_TEST_SQLITE"] = "1"
    from fastapi.testclient import TestClient
    from backend.app.api.main import app
    results = {}
    with TestClient(app) as client:
        for scenario in SCENARIOS:
            response = client.post(f"/demo-datasets/{scenario}/process")
            response.raise_for_status()
            body = response.json()
            summary = body.get("summary") or {}
            financials = summary.get("financials") or {}
            amount_checks = {}
            for side in ("ledger", "settlement"):
                row = financials.get(side) or {}
                total = row.get("total_amount")
                components = sum(row.get(key, 0.0) for key in ("matched_amount", "review_amount", "exception_amount"))
                amount_checks[side] = {"total": total, "component_sum": round(components, 2), "holds": total == round(components, 2)}
            decision_sum = sum(summary.get(key, 0) for key in ("high_confidence_matches", "needs_review", "likely_no_match"))
            results[scenario] = {
                "status": body["status"], "batch_id": body["batch_id"],
                "total_records": summary.get("total_records"),
                "candidates_generated": summary.get("candidates_generated"),
                "decision_counts": {key: summary.get(key, 0) for key in (
                    "high_confidence_matches", "needs_review", "likely_no_match", "failed_candidates")},
                "decision_count_conservation": {
                    "decisions": decision_sum, "candidates": summary.get("candidates_generated"),
                    "holds": decision_sum == summary.get("candidates_generated") and summary.get("failed_candidates", 0) == 0,
                },
                "financial_amount_conservation": amount_checks,
                "risk_flagged_decisions": summary.get("risk_flagged_decisions"),
                "structural_matches": summary.get("structural_matches"),
                "processing_time_seconds": summary.get("processing_time_seconds"),
            }
            if body["status"] != "COMPLETED":
                raise RuntimeError(f"{scenario} failed through API: {body}")
    print(json.dumps(results))


def run_demo_pass(name: str, artifact: str, embedding_backend: str) -> dict:
    env = os.environ.copy()
    env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_MODEL_ARTIFACT": artifact,
                "RECONGUARD_EMBEDDING_BACKEND": embedding_backend,
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    log = ROOT / "logs" / f"phase_s_demo_{name}.log"
    log.parent.mkdir(exist_ok=True)
    with log.open("w", encoding="utf-8") as stream:
        stream.write(f"artifact={artifact}\nembedding_backend={embedding_backend}\ntimeout_seconds=360\n")
        stream.flush()
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--demo-worker"],
                              cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=360)
    if proc.returncode:
        raise RuntimeError(f"{name} API scenarios failed; inspect {log}")
    lines = log.read_text(encoding="utf-8").splitlines()
    payload = json.loads(lines[-1])
    return {"artifact": artifact, "embedding_backend": embedding_backend,
            "scenarios": payload, "log": str(log.relative_to(ROOT))}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-worker", action="store_true")
    args = parser.parse_args()
    if args.demo_worker:
        demo_worker()
        return

    old_backend = "sentence-transformers/all-MiniLM-L6-v2"
    demo = {
        "a2": run_demo_pass("a2", NEW, "fallback_ngram_hash"),
        "v1": run_demo_pass("v1", OLD, old_backend),
    }
    deltas = {}
    for scenario in SCENARIOS:
        a2 = demo["a2"]["scenarios"][scenario]
        v1 = demo["v1"]["scenarios"][scenario]
        deltas[scenario] = {key: a2["decision_counts"][key] - v1["decision_counts"][key]
                            for key in a2["decision_counts"] if key != "failed_candidates"}

    batch = ROOT / "data/benchmarks/a2_fresh_realistic_seed20261211/ngram"
    frame = pd.read_parquet(batch / "features.parquet")
    frame.columns = [str(col) for col in frame.columns]
    source_model = joblib.load(ROOT / "models/reconguard_a2_realistic_seed42_ngram.joblib")
    from backend.app.pipeline import score_candidate_features
    packaged = joblib.load(ROOT / NEW)
    raw, calibrated, _, policy = score_candidate_features(frame, packaged)
    x = frame[packaged["feature_cols"]].to_numpy(dtype=float)
    benchmark_probability = source_model["calibrator"].predict_proba(x)[:, 1]
    benchmark_high = benchmark_probability >= .90
    benchmark_review = (benchmark_probability >= 1 / 3) & (benchmark_probability < .90)
    api_high = calibrated >= float(policy["high_threshold"])
    api_review = (calibrated >= float(policy["low_threshold"])) & ~api_high
    b2 = json.loads((ROOT / "reports/benchmarks/baselines.json").read_text(encoding="utf-8"))
    expected = b2["datasets"]["realistic"]["systems"]["chosen_a2"]["policy"]["outcomes"]
    observed = {"HIGH": int(api_high.sum()), "REVIEW": int(api_review.sum()),
                "NO_MATCH": int((~api_high & ~api_review).sum())}
    score_match = bool(np.array_equal(calibrated, benchmark_probability)
                       and np.array_equal(api_high, benchmark_high)
                       and np.array_equal(api_review, benchmark_review)
                       and observed == expected)

    from backend.app.workflow.risk import compute_risk_flags, HIGH_COMPETITION_THRESHOLD
    flag_counts = {}
    row_flags = []
    for _, row in frame.iterrows():
        flags = compute_risk_flags(row.to_dict(), str(row.relationship_type))
        row_flags.append(set(flags))
        for flag in flags:
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    anchor_ids, anchor_index = np.unique(frame.anchor_transaction_id.astype(str).to_numpy(), return_inverse=True)
    anchor_candidate_counts = np.bincount(anchor_index, minlength=len(anchor_ids)).astype(np.float64)
    per_anchor_flag_counts = {
        flag: np.bincount(anchor_index,
                          weights=np.fromiter((flag in flags for flags in row_flags), dtype=np.float64),
                          minlength=len(anchor_ids))
        for flag in flag_counts
    }
    rng = np.random.default_rng(20261209)
    bootstrap_rates = {flag: [] for flag in flag_counts}
    for _ in range(1000):
        multiplicities = np.bincount(rng.integers(0, len(anchor_ids), size=len(anchor_ids)),
                                     minlength=len(anchor_ids)).astype(np.float64)
        denominator = float(np.dot(multiplicities, anchor_candidate_counts))
        for flag in flag_counts:
            bootstrap_rates[flag].append(float(np.dot(multiplicities, per_anchor_flag_counts[flag]) / denominator))
    risk = {"candidate_groups": len(frame), "firing_counts": flag_counts,
            "firing_rates": {key: value / len(frame) for key, value in flag_counts.items()},
            "firing_rate_ci95": {key: np.quantile(values, [0.025, 0.975]).tolist()
                                 for key, values in bootstrap_rates.items()},
            "bootstrap": {"resamples": 1000, "unit": "anchor ground-truth transaction ID",
                          "seed": 20261209},
            "high_competition_threshold": HIGH_COMPETITION_THRESHOLD,
            "competing_candidate_count": {
                "mean": float(frame.competing_candidate_count.mean()),
                "p50": float(frame.competing_candidate_count.quantile(.5)),
                "p95": float(frame.competing_candidate_count.quantile(.95)),
                "fraction_ge_5": float((frame.competing_candidate_count >= 5).mean()),
            }}
    result = {
        "schema_version": 1, "artifact": NEW, "rollback_artifact": OLD,
        "demo_api_passes": demo, "decision_count_deltas_a2_minus_v1": deltas,
        "fresh_b2_realistic_rescore": {
            "source": "reports/benchmarks/baselines.json; realistic seed 20261211",
            "candidate_groups": len(frame), "outcomes": observed,
            "benchmark_outcomes": expected, "decision_match": "MATCH" if score_match else "MISMATCH",
            "max_probability_absolute_difference": float(np.max(np.abs(calibrated - benchmark_probability))),
            "backend_raw_probability_equal": bool(np.array_equal(raw, source_model["model"].predict_proba(x)[:, 1])),
        },
        "risk_flags_realistic_b2_test": risk,
        "notes": ["Synthetic evaluation evidence only.", "No model weights were retrained or modified."]
    }
    out = ROOT / "reports/benchmarks/phase_s_backend_rollout.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(out.relative_to(ROOT)),
                      "a2_demo_counts": {k:v["decision_counts"] for k,v in demo["a2"]["scenarios"].items()},
                      "v1_demo_counts": {k:v["decision_counts"] for k,v in demo["v1"]["scenarios"].items()},
                      "test_rescore": result["fresh_b2_realistic_rescore"],
                      "high_competition_rate": risk["firing_rates"].get("HIGH_COMPETITION", 0)}, indent=2))


if __name__ == "__main__":
    main()
