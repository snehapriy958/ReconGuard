"""Package the selected, already-trained realistic n-gram model for serving."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / "models" / "reconguard_a2_realistic_seed42_ngram.joblib"
TARGET = ROOT / "models" / "reconguard_a2_realistic_seed42_ngram_v1.joblib"


def main() -> None:
    bundle = joblib.load(SOURCE)
    policy = json.loads((ROOT / "configs" / "threshold_policy.json").read_text(encoding="utf-8"))
    if bundle.get("dataset") != "realistic" or bundle.get("seed") != 42:
        raise RuntimeError("source artifact is not the selected realistic seed-42 model")
    if bundle.get("embedding_backend") != "fallback_ngram_hash":
        raise RuntimeError("source artifact does not use the selected n-gram backend")
    if bundle.get("calibrator").method != "none":
        raise RuntimeError("selected A2 artifact must remain uncalibrated")
    if len(bundle.get("feature_cols", [])) != 22:
        raise RuntimeError("expected the exact 22-column A2 feature schema")

    train_features = pd.read_parquet(ROOT / "data/benchmarks/a2_realistic_seed42_ngram/train/features.parquet")
    competition = train_features["competing_candidate_count"].to_numpy(dtype=float)
    competition_threshold = float(pd.Series(competition).quantile(0.95, interpolation="linear"))

    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    bundle.update({
        "artifact_name": TARGET.name,
        "artifact_version": "a2-realistic-ngram-1",
        "feature_schema_version": "a2-22-v1",
        "calibration_method": "none",
        "threshold_policy": {
            "low_threshold": policy["low_threshold"],
            "high_threshold": policy["high_threshold"],
            "cost_assumptions": policy["cost_assumptions"],
        },
        "training_data_seed": 42,
        "training_data_version": "a2-independent-batches-ngram-v1",
        "training_data_report": "reports/benchmarks/a2_independent_batches_ngram.json",
        "training_source_commit": commit,
        "risk_policy": {
            "high_competition_percentile": 0.95,
            "high_competition_threshold": competition_threshold,
            "high_competition_comparison": ">=",
            "high_competition_fit_split": "train",
            "high_competition_fit_candidate_rows": int(len(competition)),
            "high_competition_quantile_method": "linear",
        },
    })
    joblib.dump(bundle, TARGET, compress=3)
    print(json.dumps({
        "artifact": str(TARGET.relative_to(ROOT)),
        "artifact_version": bundle["artifact_version"],
        "training_source_commit": commit,
        "feature_count": len(bundle["feature_cols"]),
        "embedding_backend": bundle["embedding_backend"],
        "embedding_backend_version": bundle["embedding_backend_version"],
        "training_data_seed": bundle["training_data_seed"],
        "threshold_policy": bundle["threshold_policy"],
        "risk_policy": bundle["risk_policy"],
    }, indent=2))


if __name__ == "__main__":
    main()
