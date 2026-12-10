"""Calibrate A2 probabilities and select policy thresholds on validation only."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.special import logit, expit
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.calibration import FeatureProbabilityCalibrator
from ml.threshold_search import dense_threshold_grid, weighted_cost_surface, select_thresholds, surface_rows
METHODS = ("none", "sigmoid", "isotonic", "v1_biased_pool_calibrator")
N_BINS = 15
FP_COST, FN_COST, REVIEW_COST = 10, 3, 1
MINILM_BACKEND = "sentence-transformers/all-MiniLM-L6-v2"


def ece(y: np.ndarray, prob: np.ndarray, weights: np.ndarray | None = None) -> tuple[float, list[dict]]:
    edges = np.linspace(0.0, 1.0, N_BINS + 1)
    bins = []
    w = np.ones(len(y), dtype=np.float64) if weights is None else weights
    total = float(w.sum())
    value = 0.0
    for idx in range(N_BINS):
        mask = ((prob >= edges[idx]) & (prob < edges[idx + 1])
                if idx < N_BINS - 1 else (prob >= edges[idx]) & (prob <= edges[idx + 1]))
        count = int(mask.sum())
        mass = float(w[mask].sum())
        if mass:
            confidence = float(np.average(prob[mask], weights=w[mask]))
            accuracy = float(np.average(y[mask], weights=w[mask]))
            value += mass / max(total, 1) * abs(confidence - accuracy)
        else:
            confidence = accuracy = None
        bins.append({"bin": idx, "lower": float(edges[idx]), "upper": float(edges[idx + 1]),
            "n": count, "weighted_n": mass, "mean_probability": confidence, "observed_positive_rate": accuracy})
    return value, bins


def metrics(y: np.ndarray, p: np.ndarray, weights: np.ndarray | None = None) -> dict:
    calibration_error, reliability = ece(y, p, weights)
    return {"n": len(y), "positives": int(y.sum()), "negatives": int(len(y) - y.sum()),
            "brier": float(brier_score_loss(y, p, sample_weight=weights)),
            "log_loss": float(log_loss(y, p, labels=[0, 1], sample_weight=weights)),
            "ece": calibration_error, "ece_bins": N_BINS, "reliability_curve": reliability}


def threshold_grid(p: np.ndarray) -> np.ndarray:
    # Kept as a compatibility wrapper for callers; values are independent of p.
    return dense_threshold_grid()


def build_cost_matrix(y: np.ndarray, p: np.ndarray, grid: np.ndarray) -> tuple[list[tuple[int,int]], np.ndarray]:
    # Legacy signature; return the compact cost surface and only strict LOW<HIGH pairs.
    surface = weighted_cost_surface(y, p, grid, fp_cost=FP_COST, fn_cost=FN_COST,
                                    review_cost=REVIEW_COST)
    pairs = [(i, j) for i in range(len(grid)) for j in range(len(grid)) if i < j]
    return pairs, surface


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=("realistic", "structural_enriched"), required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--embedding-backend", choices=(MINILM_BACKEND,"fallback_ngram_hash"), default=MINILM_BACKEND)
    parser.add_argument("--timeout-seconds", type=int, default=1800)
    args = parser.parse_args()
    suffix = "" if args.embedding_backend == MINILM_BACKEND else "_ngram"
    base = ROOT / "data/benchmarks" / f"a2_{args.dataset}_seed{args.seed}{suffix}"
    artifact_path = ROOT / "models" / f"reconguard_a2_{args.dataset}_seed{args.seed}{suffix}.joblib"
    bundle = joblib.load(artifact_path)
    cols = bundle["feature_cols"]
    train = pd.read_parquet(base / "calibration/features.parquet")
    val = pd.read_parquet(base / "val/features.parquet")
    y_cal, y_val = train.label.to_numpy(np.int8), val.label.to_numpy(np.int8)
    started = time.perf_counter()
    p_cal = bundle["model"].predict_proba(train[cols].to_numpy(dtype=np.float64))[:, 1]
    p_val = bundle["model"].predict_proba(val[cols].to_numpy(dtype=np.float64))[:, 1]
    p_cal = np.clip(p_cal, 1e-8, 1-1e-8); p_val = np.clip(p_val, 1e-8, 1-1e-8)

    sigmoid = LogisticRegression(C=1e6, solver="lbfgs", random_state=args.seed)
    sigmoid.fit(logit(p_cal).reshape(-1, 1), y_cal)
    isotonic = IsotonicRegression(out_of_bounds="clip")
    isotonic.fit(p_cal, y_cal)
    old_v1 = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")
    v1_val_features = val[cols].to_numpy(dtype=np.float64)
    calibrated = {"none": p_val,
        "sigmoid": np.clip(sigmoid.predict_proba(logit(p_val).reshape(-1, 1))[:, 1], 1e-8, 1-1e-8),
        "isotonic": np.clip(isotonic.predict(p_val), 1e-8, 1-1e-8),
        "v1_biased_pool_calibrator": np.clip(
            old_v1["calibrator"].predict_proba(v1_val_features)[:, 1], 1e-8, 1-1e-8)}
    comparison = {name: metrics(y_val, p) for name, p in calibrated.items()}
    anchor_ids = val.anchor_transaction_id.astype(str).to_numpy()
    unique_tx, anchor_index = np.unique(anchor_ids, return_inverse=True)
    ledger = pd.read_csv(base / "val/ledger.csv")
    date_map = ledger.set_index("ledger_id").txn_date.astype(str).to_dict()
    candidate_dates = pd.to_datetime([min(date_map[x] for x in value.split("|")) for value in val.ledger_public_id])
    block_keys = ((candidate_dates - candidate_dates.min()).days // 14).to_numpy()
    unique_blocks, row_blocks = np.unique(block_keys, return_inverse=True)
    rng_cal = np.random.default_rng(args.seed + 733)
    ci_draws = {name: {key: [] for key in ("brier","log_loss","ece")} for name in METHODS}
    block_ci_draws = {name: {key: [] for key in ("brier","log_loss","ece")} for name in METHODS}
    for _ in range(1000):
        mult = np.bincount(rng_cal.integers(0,len(unique_tx),size=len(unique_tx)), minlength=len(unique_tx))
        weights = mult[anchor_index].astype(np.float64)
        for name, prob in calibrated.items():
            value = metrics(y_val, prob, weights)
            for key in ci_draws[name]:
                ci_draws[name][key].append(value[key])
        block_mult = np.bincount(rng_cal.integers(0, len(unique_blocks), size=len(unique_blocks)),
                                 minlength=len(unique_blocks))
        block_weights = block_mult[row_blocks].astype(np.float64)
        for name, prob in calibrated.items():
            value = metrics(y_val, prob, block_weights)
            for key in block_ci_draws[name]:
                block_ci_draws[name][key].append(value[key])
    for name in calibrated:
        for key in ci_draws[name]:
            comparison[name][f"{key}_ci95"] = np.quantile(ci_draws[name][key],[.025,.975]).tolist()
            comparison[name][f"{key}_bootstrap_resamples"] = 1000
            comparison[name][f"{key}_bootstrap_unit"] = "anchor ground-truth transaction ID"
            comparison[name][f"{key}_anchor_transaction_ci95"] = comparison[name][f"{key}_ci95"]
            comparison[name][f"{key}_date_block_ci95"] = np.quantile(block_ci_draws[name][key],[.025,.975]).tolist()
            comparison[name][f"{key}_headline_ci95"] = [
                min(comparison[name][f"{key}_ci95"][0], comparison[name][f"{key}_date_block_ci95"][0]),
                max(comparison[name][f"{key}_ci95"][1], comparison[name][f"{key}_date_block_ci95"][1])]
            comparison[name][f"{key}_date_block_bootstrap_resamples"] = 1000
            comparison[name][f"{key}_date_block_bootstrap_unit"] = "contiguous 14-day date band"
    selected_method = min(("none", "sigmoid", "isotonic"), key=lambda name: comparison[name]["brier"])
    selected_p = calibrated[selected_method]

    grid = threshold_grid(selected_p)
    cost_surface = weighted_cost_surface(y_val, selected_p, grid, fp_cost=FP_COST,
        fn_cost=FN_COST, review_cost=REVIEW_COST)
    low_i, high_i = select_thresholds(cost_surface, grid, y_val, selected_p)
    best = {"low":float(grid[low_i]),"high":float(grid[high_i]),
            "total_cost":float(cost_surface[low_i,high_i])}
    cost_curve = surface_rows(y_val, selected_p, grid,
        len(pd.read_csv(base / "val/ledger.csv"))+len(pd.read_csv(base / "val/settlement.csv")),
        fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)

    members = anchor_index
    rng = np.random.default_rng(args.seed + 818)
    threshold_draws = []
    block_threshold_draws = []
    for _ in range(1000):
        sample = rng.integers(0, len(unique_tx), size=len(unique_tx))
        multiplicity = np.bincount(sample, minlength=len(unique_tx))
        weights = multiplicity[members].astype(np.float64)
        costs = weighted_cost_surface(y_val, selected_p, grid, weights,
            fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
        li, hi = select_thresholds(costs, grid, y_val, selected_p, weights)
        threshold_draws.append((float(grid[li]), float(grid[hi]), float(costs[li,hi])))
        block_mult = np.bincount(rng.integers(0, len(unique_blocks), size=len(unique_blocks)),
                                 minlength=len(unique_blocks))
        block_weights = block_mult[row_blocks].astype(np.float64)
        block_costs = weighted_cost_surface(y_val, selected_p, grid, block_weights,
            fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
        bli, bhi = select_thresholds(block_costs, grid, y_val, selected_p, block_weights)
        block_threshold_draws.append((float(grid[bli]), float(grid[bhi]), float(block_costs[bli,bhi])))
    draws = np.asarray(threshold_draws)
    block_draws_threshold = np.asarray(block_threshold_draws)
    outcomes = {"high_confidence_match": int((selected_p >= best["high"]).sum()),
                "needs_review": int(((selected_p >= best["low"]) & (selected_p < best["high"])).sum()),
                "likely_no_match": int((selected_p < best["low"]).sum())}
    result = {"dataset": args.dataset, "seed": args.seed,
        "embedding_backend": bundle["embedding_backend"], "calibration_fit_split": "calibration",
        "validation_selection_split": "val", "calibration_candidates": len(train),
        "validation_candidates": len(val), "validation_positives": int(y_val.sum()),
        "validation_negatives": int(len(y_val)-y_val.sum()), "ece_bins": N_BINS,
        "validation_calibration_comparison": comparison,
        "selection_metric": "lowest validation Brier among none, sigmoid, isotonic",
        "selected_calibration": selected_method, "v1_calibrator_note":
            "Existing v1 calibrator was fit on the biased labeled pool; evaluated here on MiniLM new validation features.",
        "costs": {"FP": FP_COST, "FN": FN_COST, "review": REVIEW_COST},
        "threshold_grid_points": len(grid), "threshold_pair_count":len(cost_curve),
        "threshold_grid_definition":"LOW/HIGH in {0.01,...,0.99,1/3}; strict LOW < HIGH",
        "threshold_cost_surface": cost_curve,
        "selected_thresholds": {"low": best["low"], "high": best["high"],
            "validation_cost": best["total_cost"], "outcomes": outcomes,
            "difference_from_v1": {"low_delta_vs_0.50": best["low"]-.50,
                                   "high_delta_vs_0.85": best["high"]-.85}},
        "threshold_bootstrap": {"resamples": 1000, "unit": "anchor ground-truth transaction ID",
            "anchor_selected_pair_distribution": [{"low":float(lo),"high":float(hi),"count":int(count)}
                for (lo,hi),count in sorted(Counter((float(x[0]),float(x[1])) for x in draws).items())],
            "low_ci95": np.quantile(draws[:,0],[.025,.975]).tolist(),
            "high_ci95": np.quantile(draws[:,1],[.025,.975]).tolist(),
            "cost_ci95": np.quantile(draws[:,2],[.025,.975]).tolist(),
            "exact_selected_pair_fraction": float(np.mean((draws[:,0] == best["low"]) &
                                                            (draws[:,1] == best["high"]))),
            "date_block_unit": "contiguous 14-day date band", "date_block_resamples": 1000,
            "date_block_selected_pair_distribution": [{"low":float(lo),"high":float(hi),"count":int(count)}
                for (lo,hi),count in sorted(Counter((float(x[0]),float(x[1])) for x in block_draws_threshold).items())],
            "date_block_low_ci95": np.quantile(block_draws_threshold[:,0],[.025,.975]).tolist(),
            "date_block_high_ci95": np.quantile(block_draws_threshold[:,1],[.025,.975]).tolist(),
            "date_block_cost_ci95": np.quantile(block_draws_threshold[:,2],[.025,.975]).tolist(),
            "headline_low_ci95": [min(np.quantile(draws[:,0],.025),np.quantile(block_draws_threshold[:,0],.025)),
                                  max(np.quantile(draws[:,0],.975),np.quantile(block_draws_threshold[:,0],.975))],
            "headline_high_ci95": [min(np.quantile(draws[:,1],.025),np.quantile(block_draws_threshold[:,1],.025)),
                                   max(np.quantile(draws[:,1],.975),np.quantile(block_draws_threshold[:,1],.975))]},
        "calibration_and_threshold_seconds": time.perf_counter()-started,
        "model_retrained": False}
    chosen_estimator = sigmoid if selected_method == "sigmoid" else isotonic if selected_method == "isotonic" else None
    bundle.update({"calibrator": FeatureProbabilityCalibrator(bundle["model"], selected_method,
                                                               chosen_estimator),
                   "calibration_method": selected_method,
                   "threshold_policy": {"low_threshold": best["low"], "high_threshold": best["high"],
                       "cost_assumptions": {"FP_COST": FP_COST, "FN_COST": FN_COST,
                                            "REVIEW_COST": REVIEW_COST}},
                   "validation_calibration_report": f"reports/benchmarks/a2_calibration_{args.dataset}_seed{args.seed}{suffix}.json"})
    joblib.dump(bundle, artifact_path)
    out = ROOT / "reports/benchmarks" / f"a2_calibration_{args.dataset}_seed{args.seed}{suffix}.json"
    out.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print("CALIBRATION_RESULT " + json.dumps({"report": str(out),
        "selected_method": selected_method, "thresholds": result["selected_thresholds"]}), flush=True)


if __name__ == "__main__":
    main()
