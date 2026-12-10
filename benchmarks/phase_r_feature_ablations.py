"""Descriptive feature-group ablations trained on train and evaluated on validation only."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
import compare_baselines as baseline

RESAMPLES = 1000
SEED = 77129
REL_TYPES = baseline.TYPES

GROUPS = {
    "without_reference_features": lambda c: c.startswith("reference_"),
    "without_vendor_lexical_features": lambda c: c.startswith("vendor_") and "embedding" not in c,
    "without_embedding_description_features": lambda c: "embedding" in c,
    "without_competition_features": lambda c: c in {
        "candidate_count_for_ledger", "candidate_count_for_settlement", "competing_candidate_count"},
    "without_structural_features": lambda c: c in {
        "group_size", "is_potential_many_to_one", "is_potential_one_to_many"},
}


def score_policy(y: np.ndarray, p: np.ndarray) -> dict:
    high = p >= .90
    low = p < (1 / 3)
    review = ~(high | low)
    return {"high": high, "low": low, "review": review}


def auc_context(y: np.ndarray, p: np.ndarray) -> tuple:
    order = np.argsort(p, kind="mergesort")
    sorted_p = p[order]
    _, groups = np.unique(sorted_p, return_inverse=True)
    return order, groups, y[order], int(groups.max()) + 1


def weighted_auc(context: tuple, weights: np.ndarray) -> float:
    order, groups, labels, n_groups = context
    sorted_w = weights[order]
    pos = np.bincount(groups, weights=sorted_w * labels, minlength=n_groups)
    neg = np.bincount(groups, weights=sorted_w * (1 - labels), minlength=n_groups)
    denom = float(pos.sum() * neg.sum())
    if denom == 0:
        return float("nan")
    neg_below = np.cumsum(neg) - neg
    return float(np.sum(pos * (neg_below + .5 * neg)) / denom)


def metric_difference(y: np.ndarray, rel: np.ndarray, candidate_p: np.ndarray,
                      full_p: np.ndarray, weights: np.ndarray, records: int,
                      candidate_auc: tuple | None = None, full_auc: tuple | None = None) -> dict:
    cand, full = score_policy(y, candidate_p), score_policy(y, full_p)
    def cost(policy: dict) -> float:
        fp = float((weights * ((y == 0) & policy["high"])).sum())
        fn = float((weights * ((y == 1) & policy["low"])).sum())
        review = float((weights * policy["review"]).sum())
        return (10 * fp + 3 * fn + review) * 1000 / records
    result = {"cost_per_1000_source_records": cost(cand) - cost(full)}
    for typ in REL_TYPES:
        mask = rel == typ
        pos = float((weights * ((y == 1) & mask)).sum())
        c_recalled = float((weights * ((y == 1) & mask & cand["high"])).sum())
        f_recalled = float((weights * ((y == 1) & mask & full["high"])).sum())
        result[f"recall_{typ}"] = c_recalled / max(pos, 1) - f_recalled / max(pos, 1)
    candidate_auc = candidate_auc or auc_context(y, candidate_p)
    full_auc = full_auc or auc_context(y, full_p)
    result["roc_auc"] = weighted_auc(candidate_auc, weights) - weighted_auc(full_auc, weights)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if not args.run:
        parser.error("use --run to perform the validation-only ablation experiment")

    data = ROOT / "data/benchmarks/a2_realistic_seed42_ngram"
    train = pd.read_parquet(data / "train/features.parquet")
    val = pd.read_parquet(data / "val/features.parquet")
    bundle = joblib.load(ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib")
    columns = list(bundle["feature_cols"])
    parameters = dict(bundle["model_params"])
    full_model = bundle["model"]
    y_train = train.label.to_numpy(np.int8)
    y = val.label.to_numpy(np.int8)
    rel = val.relationship_type.astype(str).to_numpy()
    x_train, x_val = train[columns].to_numpy(np.float64), val[columns].to_numpy(np.float64)
    full_p = full_model.predict_proba(x_val)[:, 1]
    full_auc = auc_context(y, full_p)
    n_records = len(pd.read_csv(data / "val/ledger.csv")) + len(pd.read_csv(data / "val/settlement.csv"))
    date_map = baseline.source_date_map(pd.read_csv(data / "val/ledger.csv"),
                                       pd.read_csv(data / "val/settlement.csv"))
    candidate_dates = baseline.candidate_dates(val, date_map)
    block = ((candidate_dates - candidate_dates.min()).days // 14).astype(str).to_numpy()
    anchors = val.anchor_transaction_id.astype(str).to_numpy()
    anchor_keys, anchor_idx = np.unique(anchors, return_inverse=True)
    block_keys, block_idx = np.unique(block, return_inverse=True)
    full_policy = score_policy(y, full_p)
    full_policy_metrics = baseline.all_policy_metrics(y, full_policy["high"], full_policy["review"], n_records)
    full_stats = {"n_candidates": len(y), "positives": int(y.sum()),
                  "roc_auc": weighted_auc(full_auc, np.ones(len(y))),
                  "cost_per_1000_source_records": full_policy_metrics["cost_per_1000_source_records"],
                  "recall_by_relationship_type": {
                      typ: float(((y == 1) & (rel == typ) & full_policy["high"]).sum() /
                                 max(int(((y == 1) & (rel == typ)).sum()), 1)) for typ in REL_TYPES}}
    output = {"provenance": "Validation-only; no test split read. Ablations are descriptive and not shipped.",
              "dataset": {"name": "realistic independent validation", "seed": 42,
                          "n_candidates": len(y), "positives": int(y.sum()),
                          "source_records": n_records,
                          "by_relationship_type": {
                              typ: {"n_candidates": int((rel == typ).sum()),
                                    "positives": int(((rel == typ) & (y == 1)).sum()),
                                    "negatives": int(((rel == typ) & (y == 0)).sum())}
                              for typ in REL_TYPES}},
              "training": {"split": "train", "n_candidates": len(train), "positives": int(y_train.sum()),
                           "negative_weighting": None, "resampling": None,
                           "same_hyperparameters_as_frozen_a2": parameters,
                           "fixed_thresholds": {"low": 1 / 3, "high": .90},
                           "embedding_backend": "fallback_ngram_hash"},
              "feature_groups_removed": {}, "full_a2_validation": full_stats,
              "bootstrap_resamples": RESAMPLES, "bootstrap_units": ["anchor_transaction_id", "14_day_date_block"],
              "headline_interval": "wider 95% paired bootstrap interval",
              "reproduction": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/phase_r_feature_ablations.log -- .venv/Scripts/python.exe benchmarks/phase_r_feature_ablations.py --run",
              "ablations": {}}
    for group_index, (name, predicate) in enumerate(GROUPS.items()):
        removed = [col for col in columns if predicate(col)]
        retained = [col for col in columns if col not in removed]
        if not removed or len(retained) < 2:
            raise RuntimeError(f"Feature group definition invalid for {name}: removed={removed}")
        started = time.perf_counter()
        model = LGBMClassifier(objective="binary", random_state=bundle.get("seed", 42),
            deterministic=True, force_col_wise=True, n_jobs=4, verbosity=-1, **parameters)
        model.fit(train[retained].to_numpy(np.float64), y_train)
        fit_seconds = time.perf_counter() - started
        ablated_p = model.predict_proba(val[retained].to_numpy(np.float64))[:, 1]
        ablated_auc = auc_context(y, ablated_p)
        point = metric_difference(y, rel, ablated_p, full_p, np.ones(len(y)), n_records,
                                  ablated_auc, full_auc)
        distributions = {}
        for unit, n_units, index in (("anchor_transaction_id", len(anchor_keys), anchor_idx),
                                     ("14_day_date_block", len(block_keys), block_idx)):
            rng = np.random.default_rng(SEED + group_index * 101 + (1 if unit.startswith("anchor") else 2))
            draws = {key: [] for key in point}
            for _ in range(RESAMPLES):
                weight = np.bincount(rng.integers(0, n_units, size=n_units), minlength=n_units)[index]
                diff = metric_difference(y, rel, ablated_p, full_p, weight, n_records,
                                         ablated_auc, full_auc)
                for metric, value in diff.items():
                    draws[metric].append(value)
            distributions[unit] = {metric: np.quantile(values, [.025, .975]).tolist()
                                   for metric, values in draws.items()}
        headline = {}
        for metric in point:
            ci_a = distributions["anchor_transaction_id"][metric]
            ci_b = distributions["14_day_date_block"][metric]
            headline[metric] = [min(ci_a[0], ci_b[0]), max(ci_a[1], ci_b[1])]
        output["feature_groups_removed"][name] = removed
        output["ablations"][name] = {"removed_columns": removed, "retained_feature_count": len(retained),
            "fit_seconds": fit_seconds, "validation_metrics": {
                "roc_auc": weighted_auc(ablated_auc, np.ones(len(y))),
                "cost_per_1000_source_records": full_stats["cost_per_1000_source_records"] + point["cost_per_1000_source_records"],
                "recall_by_relationship_type": {
                    typ: full_stats["recall_by_relationship_type"][typ] + point[f"recall_{typ}"]
                    for typ in REL_TYPES}},
            "paired_difference_ablation_minus_full_a2": point,
            "paired_difference_ci95": distributions,
            "paired_difference_headline_wider_ci95": headline,
            "all_thresholds_fixed": True, "shipped": False}
        print(json.dumps({"ablation": name, "fit_seconds": fit_seconds,
                          "paired_difference": point, "headline_ci95": headline}), flush=True)

    report_path = ROOT / "reports/benchmarks/phase_r_robustness.json"
    existing = json.loads(report_path.read_text(encoding="utf-8"))
    existing["feature_group_ablations"] = output
    report_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(report_path.relative_to(ROOT)),
                      "ablations": list(output["ablations"])}, indent=2), flush=True)


if __name__ == "__main__":
    main()
