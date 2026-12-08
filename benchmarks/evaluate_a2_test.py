"""One-shot A2 frozen-test evaluation (new model and existing v1 baseline)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.stats import beta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.calibration import FeatureProbabilityCalibrator

N_BOOT = 1000
ECE_BINS = 15
V1_HIGH, V1_LOW = 0.85, 0.50
FP_COST, FN_COST, REVIEW_COST = 10, 3, 1
MINILM_BACKEND = "sentence-transformers/all-MiniLM-L6-v2"


def row_members(values: list[str], id_map: dict[str,int]) -> tuple[np.ndarray,np.ndarray]:
    decoded = [json.loads(x) for x in values]
    width = max(map(len, decoded))
    indexes = np.zeros((len(decoded), width), dtype=np.int32)
    valid = np.zeros((len(decoded), width), dtype=bool)
    for i, row in enumerate(decoded):
        indexes[i, :len(row)] = [id_map[x] for x in row]
        valid[i, :len(row)] = True
    return indexes, valid


def metric_pack(y: np.ndarray, p: np.ndarray, high: float, low: float,
                weights: np.ndarray | None = None, score_groups: np.ndarray | None = None) -> dict:
    w = np.ones(len(y), dtype=np.float64) if weights is None else weights
    positive = y == 1
    pred = p >= high
    tp = float(w[pred & positive].sum()); fp = float(w[pred & ~positive].sum())
    fn = float(w[~pred & positive].sum())
    precision = tp / max(tp + fp, 1e-12)
    recall = tp / max(tp + fn, 1e-12)
    f1 = 2*precision*recall / max(precision + recall, 1e-12)
    brier = float(np.average((p-y)**2, weights=w))
    edges = np.linspace(0, 1, ECE_BINS+1)
    bin_index = np.minimum(np.searchsorted(edges, p, side="right")-1, ECE_BINS-1)
    ece_val = 0.0
    for b in range(ECE_BINS):
        m = bin_index == b
        mass = float(w[m].sum())
        if mass:
            ece_val += mass / max(float(w.sum()), 1e-12) * abs(float(np.average(p[m],weights=w[m]))
                                                               - float(np.average(y[m],weights=w[m])))
    # Aggregate tied probabilities once; weighted ROC and average precision need no per-draw sorting.
    if score_groups is None:
        _, score_groups = np.unique(p, return_inverse=True)
    pos_by_score = np.bincount(score_groups, weights=w*y)
    neg_by_score = np.bincount(score_groups, weights=w*(1-y))
    total_pos, total_neg = pos_by_score.sum(), neg_by_score.sum()
    neg_below = np.cumsum(neg_by_score) - neg_by_score
    roc = float(np.sum(pos_by_score * (neg_below + .5*neg_by_score)) / max(total_pos*total_neg, 1e-12))
    # Descending score groups for weighted average precision.
    pos_desc, neg_desc = pos_by_score[::-1], neg_by_score[::-1]
    tp_cum, fp_cum = np.cumsum(pos_desc), np.cumsum(neg_desc)
    ap = float(np.sum((tp_cum / np.maximum(tp_cum + fp_cum, 1e-12)) * pos_desc)
               / max(total_pos, 1e-12))
    low_mask = p < low
    review_mask = (p >= low) & (p < high)
    cost = FP_COST*fp + FN_COST*float(w[low_mask & positive].sum()) + REVIEW_COST*float(w[review_mask].sum())
    return {"precision": precision, "recall": recall, "f1": f1, "roc_auc": roc,
            "pr_auc": ap, "brier": brier, "ece": ece_val,
            "auto_match_precision": precision, "false_positives_among_auto_matches": int(((pred)&(~positive)).sum()),
            "auto_match_count": int(pred.sum()), "cost_total": cost}


def exact_conflict_rate(frame: pd.DataFrame, pred_high: np.ndarray,
                        ledger_n: int, settlement_n: int) -> dict:
    led_count: dict[str,int] = {}; stl_count: dict[str,int] = {}
    for i in np.flatnonzero(pred_high):
        for rid in str(frame.iloc[i].ledger_public_id).split("|"):
            led_count[rid] = led_count.get(rid, 0) + 1
        for rid in str(frame.iloc[i].settlement_public_id).split("|"):
            stl_count[rid] = stl_count.get(rid, 0) + 1
    led_conflicts = sum(v > 1 for v in led_count.values())
    stl_conflicts = sum(v > 1 for v in stl_count.values())
    return {"ledger_records_in_multiple_high_groups": led_conflicts, "ledger_records_in_high_groups": len(led_count),
            "ledger_conflict_fraction_of_all_records": led_conflicts / max(ledger_n,1),
            "settlement_records_in_multiple_high_groups": stl_conflicts,
            "settlement_records_in_high_groups": len(stl_count),
            "settlement_conflict_fraction_of_all_records": stl_conflicts / max(settlement_n,1),
            "source_records_in_multiple_high_groups": led_conflicts+stl_conflicts,
            "source_record_count": ledger_n+settlement_n,
            "conflict_fraction_of_all_source_records": (led_conflicts+stl_conflicts)/max(ledger_n+settlement_n,1)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=("realistic", "structural_enriched"), required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--embedding-backend", choices=(MINILM_BACKEND,"fallback_ngram_hash"), default=MINILM_BACKEND)
    parser.add_argument("--allow-repeat", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=1800)
    args = parser.parse_args()
    state = ROOT / "data/benchmarks/.state"
    state.mkdir(parents=True, exist_ok=True)
    suffix = "" if args.embedding_backend == MINILM_BACKEND else "_ngram"
    sentinel = state / f"test_evaluation_{args.dataset}_seed{args.seed}{suffix}.json"
    if sentinel.exists() and not args.allow_repeat:
        raise SystemExit(f"Refusing second test evaluation. Pass --allow-repeat to override; sentinel={sentinel}")
    override = bool(sentinel.exists() and args.allow_repeat)
    sentinel.write_text(json.dumps({"dataset": args.dataset, "seed": args.seed,
        "started_utc": datetime.now(timezone.utc).isoformat(), "allow_repeat_override": override,
        "command_override_logged": override})+"\n", encoding="utf-8")
    print(f"TEST_EVALUATION_START dataset={args.dataset} seed={args.seed} allow_repeat_override={override}", flush=True)

    base = ROOT / "data/benchmarks" / f"a2_{args.dataset}_seed{args.seed}{suffix}"
    frame = pd.read_parquet(base / "test/features.parquet")
    ledger = pd.read_csv(base / "test/ledger.csv")
    settlement = pd.read_csv(base / "test/settlement.csv")
    labels = frame.label.to_numpy(np.int8)
    cols = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")["feature_cols"]
    x = frame[cols].to_numpy(dtype=np.float64)
    new_bundle = joblib.load(ROOT / "models" / f"reconguard_a2_{args.dataset}_seed{args.seed}{suffix}.joblib")
    new_prob = new_bundle["calibrator"].predict_proba(x)[:,1]
    v1_bundle = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")
    v1_prob = v1_bundle["calibrator"].predict_proba(x)[:,1]
    models = {"A2": (new_prob, float(new_bundle["threshold_policy"]["high_threshold"]),
                      float(new_bundle["threshold_policy"]["low_threshold"])),
              "v1_frozen": (v1_prob, V1_HIGH, V1_LOW)}
    transactions, anchor_index = np.unique(frame.anchor_transaction_id.astype(str).to_numpy(), return_inverse=True)
    date_map = ledger.set_index("ledger_id").txn_date.astype(str).to_dict()
    candidate_dates = np.asarray([min(date_map[x] for x in value.split("|"))
                                  for value in frame.ledger_public_id])
    parsed_dates = pd.to_datetime(candidate_dates)
    block_keys = ((parsed_dates - parsed_dates.min()).days // 14).to_numpy()
    unique_blocks, row_block = np.unique(block_keys, return_inverse=True)
    results = {}
    for model_name, (prob, high, low) in models.items():
        model_result = {"thresholds": {"high": high, "low": low}, "n_candidates": len(frame),
            "n_positives": int(labels.sum()), "n_negatives": int(len(labels)-labels.sum()),
            "overall": {}, "by_relationship_type": {}, "policy": {}, "conflicts": {}}
        cohorts = [("overall", np.ones(len(frame), dtype=bool))] + [
            (typ, frame.relationship_type.to_numpy() == typ) for typ in ("one_to_one","one_to_many","many_to_one")]
        overall_draws = None
        overall_block_draws = None
        for name, mask in cohorts:
            y, p = labels[mask], prob[mask]
            point = metric_pack(y,p,high,low)
            _, score_groups = np.unique(p, return_inverse=True)
            draws = {key: [] for key in ("precision","recall","f1","roc_auc","pr_auc","brier","ece","cost_total")}
            block_draws = {key: [] for key in draws}
            rng = np.random.default_rng(args.seed + (0 if model_name == "A2" else 900) + len(name))
            for _ in range(N_BOOT):
                sample = rng.integers(0,len(transactions),size=len(transactions))
                multiplicity = np.bincount(sample,minlength=len(transactions))
                row_weights = multiplicity[anchor_index].astype(np.float64)
                scored = metric_pack(y,p,high,low,row_weights[mask],score_groups)
                for key in draws:
                    draws[key].append(scored[key])
                sampled_blocks = rng.integers(0, len(unique_blocks), size=len(unique_blocks))
                block_multiplicity = np.bincount(sampled_blocks, minlength=len(unique_blocks))
                block_weights = block_multiplicity[row_block].astype(np.float64)
                block_scored = metric_pack(y,p,high,low,block_weights[mask],score_groups)
                for key in block_draws:
                    block_draws[key].append(block_scored[key])
            result = {"n":int(mask.sum()),"positives":int(y.sum()),"negatives":int(len(y)-y.sum())}
            for key in draws:
                result[key] = point[key]
                result[f"{key}_ci95"] = np.quantile(draws[key],[.025,.975]).tolist()
                result[f"{key}_bootstrap_resamples"] = N_BOOT
                result[f"{key}_bootstrap_unit"] = "anchor ground-truth transaction ID"
                result[f"{key}_anchor_transaction_ci95"] = result[f"{key}_ci95"]
                result[f"{key}_date_block_ci95"] = np.quantile(block_draws[key],[.025,.975]).tolist()
                result[f"{key}_date_block_bootstrap_resamples"] = N_BOOT
                result[f"{key}_date_block_bootstrap_unit"] = "contiguous 14-day date band"
                result[f"{key}_headline_ci95"] = [min(result[f"{key}_ci95"][0], result[f"{key}_date_block_ci95"][0]),
                    max(result[f"{key}_ci95"][1], result[f"{key}_date_block_ci95"][1])]
            if name == "overall": model_result["overall"] = result
            else: model_result["by_relationship_type"][name] = result
            if name == "overall":
                overall_draws = draws
                overall_block_draws = block_draws
        high_mask = prob >= high
        low_mask = prob < low
        review_mask = ~(high_mask | low_mask)
        fp = int(((labels == 0) & high_mask).sum())
        tp = int(((labels == 1) & high_mask).sum())
        fn = int(((labels == 1) & low_mask).sum())
        review = int(review_mask.sum())
        cost = FP_COST*fp + FN_COST*fn + REVIEW_COST*review
        n_records = len(ledger)+len(settlement)
        p_lower = float(beta.ppf(.05,tp,fp+1)) if tp else 0.0
        model_result["policy"] = {"high_confidence_match":int(high_mask.sum()),"needs_review":review,
            "likely_no_match":int(low_mask.sum()),"true_positives_among_auto_matches":tp,
            "false_positives_among_auto_matches":fp,
            "auto_match_precision":tp/max(tp+fp,1),
            "auto_match_precision_anchor_ci95":model_result["overall"]["precision_anchor_transaction_ci95"],
            "auto_match_precision_date_block_ci95":model_result["overall"]["precision_date_block_ci95"],
            "auto_match_precision_bootstrap_ci95":model_result["overall"]["precision_headline_ci95"],
            "zero_false_positive_exact_precision_lower_95_one_sided":p_lower if fp == 0 else None,
            "false_discovery_rate_upper_95_one_sided":1-p_lower if fp == 0 else None,
            "false_negatives_in_likely_no_match":fn,"review_cost_units":review,
            "total_cost_units":cost,"cost_per_1000_source_records":cost*1000/max(n_records,1),
            "cost_per_1000_source_records_bootstrap_ci95":
                [min(np.quantile(overall_draws["cost_total"],[.025,.975])[0],
                     np.quantile(overall_block_draws["cost_total"],[.025,.975])[0])*1000/max(n_records,1),
                 max(np.quantile(overall_draws["cost_total"],[.025,.975])[1],
                     np.quantile(overall_block_draws["cost_total"],[.025,.975])[1])*1000/max(n_records,1)],
            "source_records":n_records,"cost_assumptions":{"FP":FP_COST,"FN":FN_COST,"review":REVIEW_COST}}
        model_result["conflicts"] = exact_conflict_rate(frame,high_mask,len(ledger),len(settlement))
        results[model_name] = model_result
    result = {"dataset":args.dataset,"seed":args.seed,"test_evaluated_once":True,
        "allow_repeat_override":override,"n_test_candidates":len(frame),
        "test_positive_rate":float(labels.mean()),"embedding_backend":new_bundle["embedding_backend"],
        "bootstrap_resamples":N_BOOT,"bootstrap_unit":"anchor ground-truth transaction ID",
        "block_bootstrap_resamples": N_BOOT, "block_bootstrap_unit": "contiguous 14-day date band",
        "headline_uncertainty_rule": "quote the wider envelope of anchor-transaction and date-block 95% intervals",
        "v1_comparison_note":("Frozen v1 model/calibrator and A2-ngram use the fallback_ngram_hash feature backend; this is the backend-matched comparison." if args.embedding_backend == "fallback_ngram_hash" else "A2-MiniLM results use MiniLM features. The backend-matched frozen-v1/A2-ngram comparison is in the separate fallback_ngram_hash test report."),
        "models":results,"conflict_resolution_note":
            "The pipeline persists each candidate decision. FinancialAccumulator applies outcome precedence per source record when computing totals, so a high-confidence outcome dominates review/no-match totals; it does not arbitrate away conflicting HIGH_CONFIDENCE groups. Conflicts remain visible in append-only decision/audit records."}
    output = ROOT / "reports/benchmarks" / f"a2_test_{args.dataset}_seed{args.seed}{suffix}.json"
    output.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    sentinel_data=json.loads(sentinel.read_text(encoding="utf-8")); sentinel_data["completed_utc"]=datetime.now(timezone.utc).isoformat(); sentinel_data["output"]=str(output.relative_to(ROOT)); sentinel.write_text(json.dumps(sentinel_data,indent=2)+"\n",encoding="utf-8")
    print("TEST_EVALUATION_RESULT "+json.dumps({"output":str(output),"allow_repeat_override":override}),flush=True)


if __name__ == "__main__":
    main()
