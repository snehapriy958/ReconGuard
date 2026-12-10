"""Decompose frozen A2 policy cost on validation only, with clustered intervals."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TYPES = ("one_to_one", "one_to_many", "many_to_one")
RESAMPLES = 1000
SEED = 91217


def _cost_components(y: np.ndarray, p: np.ndarray, rel: np.ndarray) -> dict[str, dict[str, int]]:
    high = p >= .90
    low = p < (1 / 3)
    review = ~(high | low)
    output = {name: {"false_positive_auto_count": 0, "positive_no_match_count": 0,
                     "review_candidate_count": 0, "false_positive_cost": 0,
                     "false_negative_cost": 0, "review_cost": 0}
              for name in ("overall", *TYPES)}
    for name, mask in [("overall", np.ones(len(y), dtype=bool))] + [(t, rel == t) for t in TYPES]:
        row = output[name]
        fp = int(((y == 0) & high & mask).sum())
        fn = int(((y == 1) & low & mask).sum())
        rv = int((review & mask).sum())
        row.update({"false_positive_auto_count": fp, "positive_no_match_count": fn,
                    "review_candidate_count": rv, "false_positive_cost": fp * 10,
                    "false_negative_cost": fn * 3, "review_cost": rv})
    return output


def main() -> None:
    directory = ROOT / "data/benchmarks/a2_realistic_seed42_ngram"
    validation_manifest = json.loads((directory / "val/split_report.json").read_text(encoding="utf-8"))
    frame = pd.read_parquet(directory / "val/features.parquet")
    bundle = joblib.load(ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib")
    if bundle.get("dataset") != "realistic" or bundle.get("embedding_backend") != "fallback_ngram_hash":
        raise RuntimeError("Frozen A2 artifact identity mismatch")
    y = frame.label.to_numpy(np.int8)
    prob = np.asarray(bundle["model"].predict_proba(
        frame[bundle["feature_cols"]].to_numpy(np.float64))[:, 1], dtype=np.float64)
    rel = frame.relationship_type.astype(str).to_numpy()
    if len(np.unique(y)) != 2:
        raise RuntimeError("Validation candidates need both labels")
    ledger, settlement = pd.read_csv(directory / "val/ledger.csv"), pd.read_csv(directory / "val/settlement.csv")
    n_source_records = len(ledger) + len(settlement)
    source_dates = dict(zip(ledger.ledger_id.astype(str), pd.to_datetime(ledger.txn_date)))
    source_dates.update(dict(zip(settlement.settlement_id.astype(str), pd.to_datetime(settlement.txn_date))))
    candidate_dates = []
    for row in frame.itertuples():
        ids = str(row.ledger_public_id).split("|") + str(row.settlement_public_id).split("|")
        candidate_dates.append(min(source_dates[x] for x in ids))
    candidate_dates = pd.to_datetime(candidate_dates)
    anchor = frame.anchor_transaction_id.astype(str).to_numpy()
    block = ((candidate_dates - candidate_dates.min()).days // 14).astype(int).astype(str)
    point = _cost_components(y, prob, rel)
    per_type = {}
    for name, row in point.items():
        counts = {"n_candidates": int(len(y)) if name == "overall" else int((rel == name).sum()),
                  "positives": int(y.sum()) if name == "overall" else int(((rel == name) & (y == 1)).sum()),
                  **row}
        for component in ("false_positive_cost", "false_negative_cost", "review_cost"):
            counts[component.replace("_cost", "_cost_per_1000_source_records")] = row[component] * 1000 / n_source_records
        counts["total_cost_units"] = row["false_positive_cost"] + row["false_negative_cost"] + row["review_cost"]
        counts["total_cost_per_1000_source_records"] = counts["total_cost_units"] * 1000 / n_source_records
        per_type[name] = counts

    ci_results = {}
    rng = np.random.default_rng(SEED)
    for unit, keys in (("anchor_transaction_id", anchor), ("14_day_date_block", block)):
        unique, inv = np.unique(keys, return_inverse=True)
        draws = {name: {component: [] for component in
                        ("false_positive_cost", "false_negative_cost", "review_cost", "total_cost")}
                 for name in ("overall", *TYPES)}
        for _ in range(RESAMPLES):
            weights = np.bincount(rng.integers(0, len(unique), size=len(unique)), minlength=len(unique))[inv]
            high, low = prob >= .90, prob < (1 / 3)
            review = ~(high | low)
            for name, mask in [("overall", np.ones(len(y), dtype=bool))] + [(t, rel == t) for t in TYPES]:
                fp = float((weights * ((y == 0) & high & mask)).sum() * 10)
                fn = float((weights * ((y == 1) & low & mask)).sum() * 3)
                rv = float((weights * (review & mask)).sum())
                for component, val in (("false_positive_cost", fp), ("false_negative_cost", fn),
                                       ("review_cost", rv), ("total_cost", fp + fn + rv)):
                    draws[name][component].append(val * 1000 / n_source_records)
        ci_results[unit] = {name: {component: np.quantile(values, [.025, .975]).tolist()
                                   for component, values in metrics.items()}
                            for name, metrics in draws.items()}
    headline = {}
    for name in ("overall", *TYPES):
        headline[name] = {}
        for component in ("false_positive_cost", "false_negative_cost", "review_cost", "total_cost"):
            key = component + "_per_1000_source_records" if component != "total_cost" else "total_cost_per_1000_source_records"
            a = ci_results["anchor_transaction_id"][name][component]
            b = ci_results["14_day_date_block"][name][component]
            headline[name][key] = [min(a[0], b[0]), max(a[1], b[1])]

    result = {"provenance": "Validation-only; frozen chosen A2 model; test rows and reports were not read.",
              "dataset": {"name": "realistic independent validation batch", "seed": 42,
                          "ground_truth_transactions": validation_manifest["transactions"],
                          "structural_share": validation_manifest["structural_share"],
                          "records_per_day": validation_manifest["records_per_day"]},
              "model_artifact": "models/reconguard_a2_realistic_seed42_ngram_v1.joblib",
              "noise_level_training": 1.0, "low_threshold": 1 / 3, "high_threshold": .90,
              "costs": {"false_positive": 10, "false_negative_no_match": 3, "review": 1},
              "n_candidates": len(frame), "positive_candidate_groups": int(y.sum()),
              "source_records": n_source_records, "bootstrap_resamples": RESAMPLES,
              "bootstrap_units": ["anchor_transaction_id", "14_day_date_block"],
              "headline_interval": "wider 95% percentile interval across the two cluster bootstrap units",
              "by_relationship_type": per_type, "ci95": ci_results, "headline_wider_ci95": headline,
              "dominant_component_overall": max(("false_positive_cost", "false_negative_cost", "review_cost"),
                                                   key=lambda k: per_type["overall"][k]),
              "dominant_type_by_total_cost": max(TYPES, key=lambda k: per_type[k]["total_cost_units"]),
              "reproduction": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 900 --log logs/phase_r_cost_validation.log -- .venv/Scripts/python.exe benchmarks/phase_r_cost_decomposition.py"}
    output = ROOT / "reports/benchmarks/phase_r_robustness.json"
    existing = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    existing["validation_cost_decomposition"] = result
    output.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(output.relative_to(ROOT)),
                      "dominant_component": result["dominant_component_overall"],
                      "dominant_type": result["dominant_type_by_total_cost"],
                      "by_type": {k: {"total_cost_units": v["total_cost_units"],
                                      "total_cost_per_1000_source_records": v["total_cost_per_1000_source_records"]}
                                  for k, v in per_type.items()}}, indent=2))


if __name__ == "__main__":
    main()
