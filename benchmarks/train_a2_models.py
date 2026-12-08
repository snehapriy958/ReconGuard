"""Train A2 LightGBM models with five-fold GT-transaction GroupKFold CV."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import (average_precision_score, brier_score_loss, f1_score,
                             precision_score, recall_score, roc_auc_score)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MINILM_BACKEND = "sentence-transformers/all-MiniLM-L6-v2"
PARAM_GRID = [
    {"n_estimators": 160, "learning_rate": 0.05, "num_leaves": 15, "min_child_samples": 30},
    {"n_estimators": 240, "learning_rate": 0.04, "num_leaves": 31, "min_child_samples": 40},
]
METRICS = ("precision_at_0_5", "recall_at_0_5", "f1_at_0_5", "roc_auc", "pr_auc", "brier")


def components(transaction_lists: list[str]) -> tuple[np.ndarray, dict]:
    decoded = [json.loads(x) for x in transaction_lists]
    parent: dict[str, str] = {}

    def find(item: str) -> str:
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for row in decoded:
        for item in row:
            find(item)
        for item in row[1:]:
            union(row[0], item)
    groups = np.asarray([find(row[0]) for row in decoded], dtype=object)
    counts = pd.Series(groups).value_counts()
    roots = {find(x) for x in parent}
    return groups, {"ground_truth_transactions": len(parent), "connected_components": int(counts.size),
                    "largest_component_transactions": max((sum(1 for x in parent if find(x) == root)
                                                             for root in roots), default=0),
                    "candidate_rows_per_component_p95": float(counts.quantile(.95)),
                    "candidate_rows_per_component_max": int(counts.max())}


def metric_values(y: np.ndarray, prob: np.ndarray) -> dict:
    pred = (prob >= 0.5).astype(np.int8)
    return {"precision_at_0_5": float(precision_score(y, pred, zero_division=0)),
            "recall_at_0_5": float(recall_score(y, pred, zero_division=0)),
            "f1_at_0_5": float(f1_score(y, pred, zero_division=0)),
            "roc_auc": float(roc_auc_score(y, prob)),
            "pr_auc": float(average_precision_score(y, prob)),
            "brier": float(brier_score_loss(y, prob))}


def purged_date_band_folds(frame: pd.DataFrame, dates: np.ndarray, n_splits: int = 5):
    bands = pd.qcut(pd.Series(dates).rank(method="first"), q=n_splits, labels=False).to_numpy()
    record_sets = [set(str(row.ledger_public_id).split("|")) |
                   set(str(row.settlement_public_id).split("|")) for row in frame.itertuples()]
    txn_sets = [set(json.loads(value)) for value in frame.ground_truth_transaction_ids]
    indexes = np.arange(len(frame))
    folds = []
    for band in range(n_splits):
        valid = indexes[bands == band]
        valid_records = set().union(*(record_sets[i] for i in valid))
        valid_txns = set().union(*(txn_sets[i] for i in valid))
        candidates = indexes[bands != band]
        train = np.asarray([i for i in candidates if record_sets[i].isdisjoint(valid_records)
                            and txn_sets[i].isdisjoint(valid_txns)], dtype=int)
        assert not (set().union(*(record_sets[i] for i in train)) & valid_records)
        assert not (set().union(*(txn_sets[i] for i in train)) & valid_txns)
        folds.append((train, valid, int(len(candidates)-len(train)), band))
    return folds


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=("realistic", "structural_enriched"), required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--embedding-backend", choices=(MINILM_BACKEND, "fallback_ngram_hash"), default=MINILM_BACKEND)
    parser.add_argument("--timeout-seconds", type=int, default=1800)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    feature_backend = args.embedding_backend
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = feature_backend
    suffix = "" if feature_backend == MINILM_BACKEND else "_ngram"
    data_dir = ROOT / "data/benchmarks" / f"a2_{args.dataset}_seed{args.seed}{suffix}" / "train"
    frame = pd.read_parquet(data_dir / "features.parquet")
    legacy = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")
    feature_cols = legacy["feature_cols"]
    if len(feature_cols) != 22 or frame[feature_cols].shape[1] != 22:
        raise AssertionError("Expected the fixed 22-feature A2 schema")
    x = frame[feature_cols].to_numpy(dtype=np.float64)
    y = frame["label"].to_numpy(dtype=np.int8)
    ledger = pd.read_csv(data_dir / "ledger.csv")
    date_map = ledger.set_index("ledger_id")["txn_date"].astype(str).to_dict()
    dates = np.asarray([min(date_map[x] for x in str(value).split("|"))
                        for value in frame.ledger_public_id])
    folds = purged_date_band_folds(frame, dates, 5)
    group_summary = {"method": "5 contiguous date bands; purge any shared source record or GT transaction ID",
                     "folds": []}
    trials, cv_started = [], time.perf_counter()
    for trial_index, params in enumerate(PARAM_GRID):
        fold_results = []
        for fold, (train_idx, valid_idx, purged, band) in enumerate(folds, start=1):
            model = LGBMClassifier(objective="binary", random_state=args.seed + trial_index,
                deterministic=True, force_col_wise=True, n_jobs=4, verbosity=-1, **params)
            model.fit(x[train_idx], y[train_idx])
            prob = model.predict_proba(x[valid_idx])[:, 1]
            scores = metric_values(y[valid_idx], prob)
            scores.update({"fold": fold, "n_train": len(train_idx), "n_valid": len(valid_idx),
                           "positives_valid": int(y[valid_idx].sum()), "date_band": int(band),
                           "candidates_purged": purged, "shared_record_ids": 0,
                           "shared_transaction_ids": 0})
            fold_results.append(scores)
            if trial_index == 0:
                group_summary["folds"].append({"fold": fold, "date_band": int(band),
                    "n_train": int(len(train_idx)), "n_valid": int(len(valid_idx)),
                    "candidates_purged": purged, "shared_record_ids": 0, "shared_transaction_ids": 0})
            print(json.dumps({"trial": trial_index + 1, "fold": fold, **scores}), flush=True)
        metric_aggregate = {}
        rng = np.random.default_rng(args.seed + trial_index)
        for name in METRICS:
            values = np.asarray([x[name] for x in fold_results])
            boot = np.asarray([rng.choice(values, size=len(values), replace=True).mean()
                               for _ in range(1000)])
            metric_aggregate[name] = {"mean": float(values.mean()),
                "std": float(values.std(ddof=1)), "n_folds": len(values),
                "ci95_fold_bootstrap": np.quantile(boot, [.025, .975]).tolist(),
                "bootstrap_resamples": 1000}
        trials.append({"params": params, "folds": fold_results, "metrics": metric_aggregate,
                       "selection_pr_auc": metric_aggregate["pr_auc"]["mean"]})
    selected = max(trials, key=lambda trial: trial["selection_pr_auc"])
    cv_seconds = time.perf_counter() - cv_started
    final = LGBMClassifier(objective="binary", random_state=args.seed, deterministic=True,
        force_col_wise=True, n_jobs=4, verbosity=-1, **selected["params"])
    final_started = time.perf_counter()
    final.fit(x, y)
    final_fit_seconds = time.perf_counter() - final_started
    from ml.features.embeddings import get_shared_backend
    embedding_object = get_shared_backend()
    embedding_fingerprint = embedding_object.fingerprint
    artifact = {"model": final, "feature_cols": feature_cols, "embedding_backend": feature_backend,
        "embedding_backend_package_version": embedding_fingerprint["package_version"],
        "embedding_backend_files_sha256": embedding_fingerprint["files_sha256"],
        "embedding_backend_snapshot_revision": embedding_fingerprint.get("snapshot_revision"),
        "embedding_backend_fingerprint": embedding_fingerprint,
        "embedding_backend_version": embedding_object.backend_version,
        "dataset": args.dataset, "seed": args.seed, "split_protocol": "independent batches; fit on train only",
        "model_params": selected["params"], "cv_selection_metric": "mean PR-AUC",
        "model_retrained": True, "scale_pos_weight": None, "resampling": None}
    model_suffix = "" if feature_backend == MINILM_BACKEND else "_ngram"
    artifact_path = ROOT / "models" / f"reconguard_a2_{args.dataset}_seed{args.seed}{model_suffix}.joblib"
    joblib.dump(artifact, artifact_path)
    report = {"dataset": args.dataset, "seed": args.seed, "train_candidates": len(frame),
        "train_positives": int(y.sum()), "train_negatives": int(len(y)-y.sum()),
        "train_positive_rate": float(y.mean()), "feature_count": len(feature_cols),
        "embedding_backend": feature_backend, "embedding_backend_fingerprint": embedding_fingerprint,
        "scale_pos_weight": None, "resampling": None,
        "cross_validation": group_summary, "parameter_grid": PARAM_GRID, "trials": trials,
        "selected_params": selected["params"], "selection_metric": "mean purged date-band PR-AUC",
        "cross_validation_seconds": cv_seconds, "final_fit_seconds": final_fit_seconds,
        "artifact": str(artifact_path.relative_to(ROOT))}
    out = ROOT / "reports/benchmarks" / f"a2_training_{args.dataset}_seed{args.seed}{model_suffix}.json"
    out.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("TRAINING_RESULT " + json.dumps({"report": str(out), "artifact": str(artifact_path),
                                           "selected_params": selected["params"]}), flush=True)


if __name__ == "__main__":
    main()
