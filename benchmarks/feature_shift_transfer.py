"""Compare candidate-count features and transfer-score the frozen Phase 4 model."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import precision_score, recall_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate
from ml.features.group_extractor import build_all_candidate_groups, extract_group_features
from ml.features import embeddings

FEATURES = ("candidate_count_for_ledger", "candidate_count_for_settlement", "competing_candidate_count")


def summarize(values: pd.Series) -> dict:
    a = values.to_numpy(dtype=float)
    return {"n": int(len(a)), "mean": round(float(a.mean()), 6),
            "p50": float(np.quantile(a, .5)), "p95": float(np.quantile(a, .95))}


def bootstrap_metric(y: np.ndarray, pred: np.ndarray, transaction_ids: list[tuple[str, ...]],
                    metric: str, seed: int) -> dict:
    n = len(y)
    if n == 0:
        return {"n": 0, "estimate": None, "ci95": [None, None], "resamples": 1000}
    transaction_universe = sorted({txn for ids in transaction_ids for txn in ids})
    txn_index = {txn: i for i, txn in enumerate(transaction_universe)}
    member_indices = [np.asarray([txn_index[x] for x in ids], dtype=np.int32) for ids in transaction_ids]
    rng = np.random.default_rng(seed)
    points = np.empty(1000, dtype=float)
    # Resample ground-truth transaction IDs. Candidate rows are weighted by
    # the average multiplicity of their member transactions, preserving the
    # correlation created by corruption variants from the same source txn.
    for b in range(1000):
        sampled = rng.integers(0, len(transaction_universe), size=len(transaction_universe))
        multiplicity = np.bincount(sampled, minlength=len(transaction_universe))
        weights = np.asarray([multiplicity[ix].mean() for ix in member_indices], dtype=float)
        tp = float(weights[(y == 1) & (pred == 1)].sum())
        fp = float(weights[(y == 0) & (pred == 1)].sum())
        fn = float(weights[(y == 1) & (pred == 0)].sum())
        points[b] = tp / (tp + fp) if metric == "precision" and tp + fp else (
            tp / (tp + fn) if metric == "recall" and tp + fn else 0.0)
    estimate = (precision_score(y, pred, zero_division=0) if metric == "precision"
                else recall_score(y, pred, zero_division=0))
    return {"n": n, "estimate": round(float(estimate), 6),
            "ci95": [round(float(v), 6) for v in np.quantile(points, [.025, .975])],
            "resamples": 1000, "bootstrap_unit": "ground-truth transaction ID",
            "n_ground_truth_transactions": len(transaction_universe),
            "multi_transaction_candidate_weight": "mean bootstrap multiplicity across member transaction IDs"}


def score_data(name: str, data_dir: Path, bundle: dict) -> dict:
    ledger = pd.read_csv(data_dir / "ledger.csv")
    settlement = pd.read_csv(data_dir / "settlement.csv")
    ledger_idx = ledger.set_index("ledger_id")
    settlement_idx = settlement.set_index("settlement_id")
    v1 = blocking_v1(ledger, settlement)
    v2 = generate_structural_candidates(ledger, settlement)
    groups = build_all_candidate_groups(v1, v2)
    has_description = "description" in ledger.columns and "description" in settlement.columns
    features, _ = extract_group_features(groups, ledger_idx, settlement_idx, has_description)
    distribution = {feature: summarize(features[feature]) for feature in FEATURES}
    result = {"dataset": name, "ledger_records": len(ledger), "settlement_records": len(settlement),
              "v1_candidates": len(v1), "v2_candidates": len(v2), "total_candidates": len(features),
              "feature_distributions": distribution}

    if name != "constant_density_5000":
        return result

    ledger_truth = pd.read_csv(data_dir / "_hidden_ledger_truth.csv").set_index("ledger_id")
    settlement_truth = pd.read_csv(data_dir / "_hidden_settlement_truth.csv").set_index("settlement_id")
    match_map = json.loads((data_dir / "_hidden_match_map.json").read_text(encoding="utf-8"))
    positive = {(frozenset(x["ledger_ids"]), frozenset(x["settlement_ids"])) for x in match_map}
    cols = bundle["feature_cols"]
    X = features[cols].to_numpy(dtype=float)
    probs = bundle["calibrator"].predict_proba(X)[:, 1]
    y = []
    split_for_candidate = []
    transactions_for_candidate = []
    for _, row in features.iterrows():
        lids = row.ledger_public_id.split("|")
        sids = row.settlement_public_id.split("|")
        splits = {str(ledger_truth.loc[lid, "_split"]) for lid in lids}
        splits.update(str(settlement_truth.loc[sid, "_split"]) for sid in sids)
        split = next(iter(splits)) if len(splits) == 1 else "cross_split"
        split_for_candidate.append(split)
        txns = set()
        for lid in lids:
            txns.update(str(ledger_truth.loc[lid, "_gt_txn_id"]).split("|"))
        for sid in sids:
            txns.update(str(settlement_truth.loc[sid, "_gt_txn_id"]).split("|"))
        transactions_for_candidate.append(tuple(sorted(txns)))
        y.append(int((frozenset(lids), frozenset(sids)) in positive))
    y = np.asarray(y, dtype=np.int8)
    split_arr = np.asarray(split_for_candidate)
    pred = probs >= 0.5
    per_type = {}
    for i, typ in enumerate(("one_to_one", "one_to_many", "many_to_one")):
        mask = (split_arr == "test") & (features.relationship_type_candidate.to_numpy() == typ)
        yy, pp = y[mask], pred[mask]
        txn_rows = [ids for ids, keep in zip(transactions_for_candidate, mask) if keep]
        per_type[typ] = {"n_candidates": int(mask.sum()), "n_positive": int(yy.sum()),
                         "precision": bootstrap_metric(yy, pp, txn_rows, "precision", 4200 + i),
                         "recall": bootstrap_metric(yy, pp, txn_rows, "recall", 5200 + i)}
    result["transfer_check_only_not_headline"] = {
        "model_artifact": "models/reconlens_phase4_final.joblib",
        "model_artifact_sha256": hashlib.sha256((ROOT / "models/reconlens_phase4_final.joblib").read_bytes()).hexdigest(),
        "no_retraining": True, "threshold": 0.5,
        "test_candidates": int((split_arr == "test").sum()), "by_relationship_type": per_type,
        "note": "Transfer check on synthetic constant-density distribution; not used for model or threshold selection."}
    return result


def main():
    bundle = joblib.load(ROOT / "models" / "reconlens_phase4_final.joblib")
    legacy = ROOT / "data" / "raw"
    with tempfile.TemporaryDirectory(prefix="feature-shift-5000-") as td:
        constant = Path(td)
        generate(5000, 42, constant, 1.0, 0.14, 3)
        # The checked-in Phase 4 feature report says the frozen model was trained
        # with fallback_ngram_hash. Pin that backend explicitly for a valid transfer
        # check, independent of whether MiniLM happens to be cached on this machine.
        fallback = object.__new__(embeddings.EmbeddingBackend)
        fallback.backend_name = "fallback_ngram_hash"
        fallback.dim = embeddings.FALLBACK_DIM
        fallback._model = None
        embeddings._shared_backend = fallback
        report = {"seed": 42, "constant_density_records_per_day": 3,
                  "embedding_backend": "fallback_ngram_hash (pinned to existing feature report)",
                  "results": [score_data("original_600", legacy, bundle),
                              score_data("constant_density_5000", constant, bundle)]}
    out = ROOT / "reports" / "benchmarks" / "feature_shift_transfer.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"WROTE {out}")


if __name__ == "__main__":
    main()
