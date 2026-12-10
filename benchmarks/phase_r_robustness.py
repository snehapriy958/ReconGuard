"""Frozen-model noise robustness evaluation on newly generated test batches."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
import compare_baselines as baseline
from compare_baselines_b2 import exact_matches, v2_decisions

NOISE_SEEDS = {0.0: 20261220, 0.25: 20261221, 0.5: 20261222, 0.75: 20261223, 1.0: 20261224}
REL_TYPES = baseline.TYPES
BOOTSTRAPS = 1000
CI_SEED = 19077


def fitted_lr() -> tuple[StandardScaler, LogisticRegression, LogisticRegression, list[str]]:
    train_path = ROOT / "data/benchmarks/a2_realistic_seed42_ngram/train/features.parquet"
    cal_path = ROOT / "data/benchmarks/a2_realistic_seed42_ngram/calibration/features.parquet"
    train, cal = pd.read_parquet(train_path), pd.read_parquet(cal_path)
    cols = joblib.load(ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib")["feature_cols"]
    scaler = StandardScaler().fit(train[cols].to_numpy(np.float64))
    lr = LogisticRegression(C=1.0, solver="lbfgs", random_state=42, max_iter=2000)
    lr.fit(scaler.transform(train[cols].to_numpy(np.float64)), train.label.to_numpy(np.int8))
    cal_p = lr.predict_proba(scaler.transform(cal[cols].to_numpy(np.float64)))[:, 1]
    sigmoid = LogisticRegression(C=1e6, solver="lbfgs", random_state=42, max_iter=1000)
    sigmoid.fit(logit(np.clip(cal_p, 1e-8, 1 - 1e-8)).reshape(-1, 1), cal.label.to_numpy(np.int8))
    return scaler, lr, sigmoid, cols


def probabilities_and_cis(frame: pd.DataFrame, ledger: pd.DataFrame, settlement: pd.DataFrame,
                          systems: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
                          n_records: int, seed: int) -> dict:
    y = frame.label.to_numpy(np.int8)
    rel = frame.relationship_type.astype(str).to_numpy()
    anchor = frame.anchor_transaction_id.astype(str).to_numpy()
    dates = baseline.candidate_dates(frame, baseline.source_date_map(ledger, settlement))
    block = ((dates - dates.min()).days // 14).to_numpy().astype(str)
    anchor_keys, anchor_idx = np.unique(anchor, return_inverse=True)
    block_keys, block_idx = np.unique(block, return_inverse=True)
    result = {}
    rel = frame.relationship_type.astype(str).to_numpy()
    cohorts = {"overall": np.ones(len(y), dtype=bool), **{typ: rel == typ for typ in REL_TYPES}}
    for offset, (name, (prob, high, review)) in enumerate(systems.items()):
        metrics = baseline.with_intervals(y, high, review, rel, anchor_idx, block_idx,
                                          len(anchor_keys), len(block_keys), n_records, seed + offset * 29)
        point_fp = int(((y == 0) & high).sum())
        fp_draws = {cohort: {} for cohort in cohorts}
        for unit, n_units, idx in (("anchor_transaction_id", len(anchor_keys), anchor_idx),
                                   ("14_day_date_block", len(block_keys), block_idx)):
            rng = np.random.default_rng(seed + offset * 29 + (1 if unit.startswith("anchor") else 2))
            draws = {cohort: [] for cohort in cohorts}
            for _ in range(BOOTSTRAPS):
                weight = np.bincount(rng.integers(0, n_units, size=n_units), minlength=n_units)[idx]
                for cohort, mask in cohorts.items():
                    draws[cohort].append(float((weight * ((y == 0) & high & mask)).sum()))
            for cohort in cohorts:
                fp_draws[cohort][unit] = np.quantile(draws[cohort], [.025, .975]).tolist()
        for cohort, mask in cohorts.items():
            ci_unit = fp_draws[cohort]
            ci_unit["headline_wider"] = [
                min(ci_unit["anchor_transaction_id"][0], ci_unit["14_day_date_block"][0]),
                max(ci_unit["anchor_transaction_id"][1], ci_unit["14_day_date_block"][1]),
            ]
            if cohort == "overall":
                point_count = point_fp
            else:
                point_count = int((((y == 0) & high) & mask).sum())
            metrics[cohort]["auto_match_false_positive_count"] = point_count
            metrics[cohort]["auto_match_false_positive_count_ci95"] = ci_unit
        result[name] = {"overall": metrics["overall"],
                        "by_relationship_type": {typ: metrics[typ] for typ in REL_TYPES},
                        "auto_match_false_positive_count": point_fp,
                        "auto_match_false_positive_count_ci95": fp_draws["overall"],
                        "threshold_policy": {"high": 0.90, "low": 1 / 3,
                                             "rule_v2": "validation-selected rule parameters from baselines.json"}}
    return result


def render_noise_curve(report: dict, output_path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    levels = sorted(float(value) for value in report["noise_levels"])
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    styles = {"frozen_a2": ("A2 LightGBM", "#1f77b4"),
              "rule_v2": ("Rule v2", "#ff7f0e"),
              "logistic_regression": ("Logistic regression", "#2ca02c")}
    for system, (label, color) in styles.items():
        costs = [report["noise_levels"][str(level)]["systems"][system]["overall"]["cost_per_1000_source_records"] for level in levels]
        cost_ci = [report["noise_levels"][str(level)]["systems"][system]["overall"]["ci95"]["cost_per_1000_source_records"]["headline_wider"] for level in levels]
        recall = [report["noise_levels"][str(level)]["systems"][system]["overall"]["recall"] for level in levels]
        recall_ci = [report["noise_levels"][str(level)]["systems"][system]["overall"]["ci95"]["recall"]["headline_wider"] for level in levels]
        axes[0].plot(levels, costs, marker="o", label=label, color=color)
        axes[0].fill_between(levels, [x[0] for x in cost_ci], [x[1] for x in cost_ci], color=color, alpha=.15)
        axes[1].plot(levels, recall, marker="o", label=label, color=color)
        axes[1].fill_between(levels, [x[0] for x in recall_ci], [x[1] for x in recall_ci], color=color, alpha=.15)
    axes[0].set(title="Cost under increasing synthetic noise", xlabel="Generator noise level",
                ylabel="Cost per 1,000 source records")
    axes[1].set(title="Auto-match recall under increasing noise", xlabel="Generator noise level",
                ylabel="Recall")
    for axis in axes:
        axis.grid(alpha=.25)
        axis.legend()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=160)
    plt.close(fig)


def evaluate() -> dict:
    model_path = ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib"
    a2 = joblib.load(model_path)
    if a2.get("embedding_backend") != "fallback_ngram_hash" or a2.get("threshold_policy", {}).get("high_threshold") != .90:
        raise RuntimeError("A2 artifact or frozen policy mismatch")
    lr_scaler, lr_model, lr_sigmoid, feature_cols = fitted_lr()
    base_reports = json.loads((ROOT / "reports/benchmarks/baselines.json").read_text(encoding="utf-8"))
    rule_params = base_reports["datasets"]["realistic"]["systems"]["rule_v2_exact_then_fuzzy"]["config"]["fuzzy_parameters"]
    result = {"provenance": "Descriptive robustness curve; fresh independent test batches; no model or threshold tuning.",
              "training_data_noise_level": 1.0,
              "structural_share": .14, "records_per_day": 3, "ground_truth_transactions_per_batch": 5000,
              "batch_seeds": {str(k): v for k, v in NOISE_SEEDS.items()},
              "model_artifacts": {"a2": str(model_path.relative_to(ROOT)),
                                  "logistic_regression": "frozen B2 baseline recipe; fit once on realistic train, sigmoid calibrated once on calibration, then reused across noise levels"},
              "rule_v2_parameters": rule_params, "bootstrap_resamples": BOOTSTRAPS,
              "bootstrap_units": ["anchor_transaction_id", "14_day_date_block"],
              "headline_interval": "wider 95% cluster-bootstrap interval",
              "reproduction": {"prepare_each_noise_level": [
                  ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/phase_r_prepare_noise_{noise}.log -- .venv/Scripts/python.exe benchmarks/prepare_a2_batches.py --worker --dataset realistic --split test --seed {seed} --share 0.14 --embedding-backend fallback_ngram_hash --size 5000 --records-per-day 3 --noise-level {noise_value} --id-offset {id_offset} --data-dir data/benchmarks/phase_r_robustness_noise_{noise_value}/test"
                  for noise, seed in NOISE_SEEDS.items()
                  for noise_value, id_offset in [(f"{noise:.2f}", 20000000 + int(noise * 400000))]],
                  "evaluate": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 900 --log logs/phase_r_noise_evaluation.log -- .venv/Scripts/python.exe benchmarks/phase_r_robustness.py --evaluate"},
              "noise_levels": {}}
    for noise, seed in NOISE_SEEDS.items():
        data_dir = ROOT / "data/benchmarks" / f"phase_r_robustness_noise_{noise:.2f}"
        split_report = json.loads((data_dir / "test/split_report.json").read_text(encoding="utf-8"))
        frame = pd.read_parquet(data_dir / "test/features.parquet")
        ledger = pd.read_csv(data_dir / "test/ledger.csv")
        settlement = pd.read_csv(data_dir / "test/settlement.csv")
        y = frame.label.to_numpy(np.int8)
        x_a2 = frame[a2["feature_cols"]].to_numpy(np.float64)
        a2_prob = np.asarray(a2["model"].predict_proba(x_a2)[:, 1], dtype=np.float64)
        a2_high, a2_review = a2_prob >= .90, (a2_prob >= 1 / 3) & (a2_prob < .90)
        lr_raw = lr_model.predict_proba(lr_scaler.transform(frame[feature_cols].to_numpy(np.float64)))[:, 1]
        lr_prob = lr_sigmoid.predict_proba(logit(np.clip(lr_raw, 1e-8, 1 - 1e-8)).reshape(-1, 1))[:, 1]
        lr_high, lr_review = lr_prob >= .90, (lr_prob >= 1 / 3) & (lr_prob < .90)
        exact = exact_matches(frame, ledger, settlement)
        vendor = baseline.compute_rule_vendor_scores(frame, ledger, settlement)
        rv2_high, rv2_review = v2_decisions(frame, vendor, rule_params, exact)
        systems = {"frozen_a2": (a2_prob, a2_high, a2_review),
                   "rule_v2": (np.full(len(frame), np.nan), rv2_high, rv2_review),
                   "logistic_regression": (lr_prob, lr_high, lr_review)}
        source_records = len(ledger) + len(settlement)
        metrics = probabilities_and_cis(frame, ledger, settlement, systems, source_records, CI_SEED + seed)
        result["noise_levels"][str(noise)] = {
            "seed": seed, "noise_level": noise, "transactions": split_report["transactions"],
            "source_records": source_records, "candidate_groups": len(frame),
            "positive_candidate_groups": int(y.sum()), "negative_candidate_groups": int(len(y) - y.sum()),
            "feature_cache_sha256": split_report["feature_cache_sha256"],
            "blocking_recall_by_relationship_type": split_report["blocking_recall_by_relationship_type"],
            "systems": metrics}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    if not args.evaluate:
        parser.error("use --evaluate after preparing the five bounded noise batches")
    report = evaluate()
    path = ROOT / "reports/benchmarks/phase_r_robustness.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    old["noise_robustness"] = report
    path.write_text(json.dumps(old, indent=2) + "\n", encoding="utf-8")
    render_noise_curve(report, ROOT / "docs/assets/phase-r-noise-robustness.png")
    print(json.dumps({"report": str(path.relative_to(ROOT)),
                      "levels": {k: {n: {"precision": v["overall"]["precision"],
                                         "recall": v["overall"]["recall"],
                                         "f1": v["overall"]["f1"],
                                         "cost_per_1000_source_records": v["overall"]["cost_per_1000_source_records"],
                                         "auto_match_false_positive_count": v["auto_match_false_positive_count"]}
                                   for n, v in x["systems"].items()}
                                for k, x in report["noise_levels"].items()}}, indent=2), flush=True)


if __name__ == "__main__":
    main()
