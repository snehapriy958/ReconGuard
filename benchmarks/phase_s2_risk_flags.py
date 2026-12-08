"""Measure TRAIN-fitted competition flag rates on the two frozen fresh batches."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ARTIFACT = ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib"
SEED = 20261209
RESAMPLES = 1000


def rate_ci(frame: pd.DataFrame, threshold: float, seed: int) -> dict:
    values = frame.competing_candidate_count.to_numpy(dtype=float)
    flagged = values >= threshold
    anchors, index = np.unique(frame.anchor_transaction_id.astype(str).to_numpy(), return_inverse=True)
    per_anchor_n = np.bincount(index, minlength=len(anchors)).astype(float)
    per_anchor_flagged = np.bincount(index, weights=flagged.astype(float), minlength=len(anchors))
    rng = np.random.default_rng(seed)
    rates = np.empty(RESAMPLES)
    for i in range(RESAMPLES):
        multiplicity = np.bincount(rng.integers(0, len(anchors), size=len(anchors)), minlength=len(anchors))
        rates[i] = np.dot(multiplicity, per_anchor_flagged) / np.dot(multiplicity, per_anchor_n)
    return {
        "candidate_groups": int(len(frame)),
        "flagged_groups": int(flagged.sum()),
        "firing_rate": float(flagged.mean()),
        "firing_rate_ci95_anchor_id": np.quantile(rates, [0.025, 0.975]).tolist(),
        "competing_candidate_count": {
            "mean": float(values.mean()), "p50": float(np.quantile(values, .5)),
            "p95": float(np.quantile(values, .95)), "max": float(values.max()),
        },
        "bootstrap": {"resamples": RESAMPLES, "unit": "anchor transaction ID", "seed": seed},
    }


def main() -> None:
    bundle = joblib.load(ARTIFACT)
    policy = bundle["risk_policy"]
    threshold = float(policy["high_competition_threshold"])
    datasets = {}
    for name, directory in (
        ("realistic", "a2_fresh_realistic_seed20261211/ngram"),
        ("structural_enriched", "a2_fresh_enriched_seed20261212/ngram"),
    ):
        frame = pd.read_parquet(ROOT / "data/benchmarks" / directory / "features.parquet")
        datasets[name] = rate_ci(frame, threshold, SEED + len(datasets))
    result = {
        "schema_version": 1,
        "scope": "Risk flag measurement only; threshold fit from TRAIN candidate rows, never from validation/test.",
        "artifact": str(ARTIFACT.relative_to(ROOT)),
        "risk_policy": policy,
        "fresh_test_batches": datasets,
    }
    out = ROOT / "reports/benchmarks/phase_s2_risk_flags.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(out.relative_to(ROOT)), "threshold": threshold,
                      "firing_rates": {k: v["firing_rate"] for k, v in datasets.items()},
                      "cis": {k: v["firing_rate_ci95_anchor_id"] for k, v in datasets.items()}}, indent=2))


if __name__ == "__main__":
    main()
