"""Validation-only structural recall diagnosis for the frozen A2 artifact."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.candidate_generation.blocking_v2_reference import (
    ABSOLUTE_TOLERANCE_FLOOR, DATE_WINDOW_DAYS, RELATIVE_TOLERANCE, _within_tolerance,
)
from ml.features.group_extractor import build_all_candidate_groups

BASE = ROOT / "data/benchmarks/a2_realistic_seed42_ngram/val"
ARTIFACT = ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib"
OUT = ROOT / "reports/benchmarks/phase_s2_structural_recall_validation.json"
TYPES = ("one_to_many", "many_to_one")
LOW, HIGH = 1 / 3, .90
FP_COST, FN_COST, REVIEW_COST = 10, 3, 1
RESAMPLES = 1000
BOOT_SEED = 20261209


def ids_key(ledger: tuple | list, settlement: tuple | list) -> tuple[str, str]:
    return "|".join(sorted(map(str, ledger))), "|".join(sorted(map(str, settlement)))


def string_ids(value: object) -> list[str]:
    if isinstance(value, str):
        return value.split("|") if value else []
    if isinstance(value, (list, tuple, np.ndarray)):
        return list(map(str, value))
    return []


def summary(values: np.ndarray) -> dict:
    values = np.asarray(values, dtype=float)
    if not len(values):
        return {"n": 0}
    q = np.quantile(values, [0, .1, .25, .5, .75, .9, .95, 1]).tolist()
    return {"n": int(len(values)), "mean": float(values.mean()),
            "min_p10_p25_p50_p75_p90_p95_max": q}


def bootstrap_rates(rows: list[dict], seed: int) -> dict:
    """Cluster-bootstrap category rates by anchor ID and 14-day group-date band."""
    rng = np.random.default_rng(seed)
    result = {}
    for unit in ("anchor", "14_day_block"):
        groups: dict[str, list[dict]] = {}
        for row in rows:
            key = str(row["anchor_transaction_id"] if unit == "anchor" else row["date_block"])
            groups.setdefault(key, []).append(row)
        keys = np.array(list(groups), dtype=object)
        rates = {category: [] for category in ("not_generated", "below_low", "review", "above_high")}
        for _ in range(RESAMPLES):
            sampled = rng.choice(keys, size=len(keys), replace=True)
            sample_rows = [row for key in sampled for row in groups[str(key)]]
            denom = len(sample_rows)
            if not denom:
                continue
            for category in rates:
                rates[category].append(sum(r["outcome"] == category for r in sample_rows) / denom)
        result[unit] = {category: np.quantile(values, [.025, .975]).tolist()
                        for category, values in rates.items()}
    result["headline_wider"] = {
        category: [min(result["anchor"][category][0], result["14_day_block"][category][0]),
                   max(result["anchor"][category][1], result["14_day_block"][category][1])]
        for category in result["anchor"]
    }
    return result


def auc_cis(frame: pd.DataFrame, probs: np.ndarray, mask: np.ndarray, seed: int) -> dict:
    subset = frame.loc[mask].copy().reset_index(drop=True)
    y = subset.label.to_numpy(dtype=np.int8)
    p = probs[mask]
    point = float(roc_auc_score(y, p))
    by = {}
    for unit, keys in (
        ("anchor_transaction_id", subset.anchor_transaction_id.astype(str).to_numpy()),
        ("14_day_block", subset.date_block.to_numpy()),
    ):
        unique, inverse = np.unique(keys, return_inverse=True)
        rng = np.random.default_rng(seed + len(by))
        aucs = []
        for _ in range(RESAMPLES):
            mult = np.bincount(rng.integers(0, len(unique), size=len(unique)), minlength=len(unique))
            weights = mult[inverse]
            valid = weights > 0
            if len(np.unique(y[valid])) < 2:
                continue
            aucs.append(roc_auc_score(y[valid], p[valid], sample_weight=weights[valid]))
        by[unit] = np.quantile(aucs, [.025, .975]).tolist()
    by["headline_wider"] = [min(by["anchor_transaction_id"][0], by["14_day_block"][0]),
                            max(by["anchor_transaction_id"][1], by["14_day_block"][1])]
    return {"n": int(len(y)), "positives": int(y.sum()), "negatives": int((y == 0).sum()),
            "roc_auc": point, "roc_auc_ci95": by,
            "positive_probability": summary(p[y == 1]), "negative_probability": summary(p[y == 0])}


def policy_metrics(frame: pd.DataFrame, probs: np.ndarray, low: float, high: float,
                   missing_positives: int, source_records: int) -> dict:
    y = frame.label.to_numpy(dtype=np.int8)
    auto = probs >= high
    review = (probs >= low) & ~auto
    no = probs < low
    fp = int(((y == 0) & auto).sum())
    fn = int(((y == 1) & no).sum()) + int(missing_positives)
    reviews = int(review.sum())
    cost = FP_COST * fp + FN_COST * fn + REVIEW_COST * reviews
    return {"low": float(low), "high": float(high), "false_positives": fp,
            "false_negatives_including_blocking_misses": fn, "unblocked_true_groups": int(missing_positives),
            "reviews": reviews, "cost_units": cost,
            "cost_per_1000_source_records": float(cost * 1000 / source_records)}


def policy_bootstrap_ci(frame: pd.DataFrame, probs: np.ndarray, low: float, high: float,
                        true_groups: list[dict], source_records: int, seed: int) -> dict:
    y = frame.label.to_numpy(dtype=np.int8)
    anchor = frame.anchor_transaction_id.astype(str).to_numpy()
    result = {}
    for unit, keys in (("anchor_transaction_id", anchor),
                       ("14_day_block", frame.date_block.to_numpy())):
        unique, inv = np.unique(keys, return_inverse=True)
        union_keys = list(map(str, unique))
        group_cluster = np.array([str(g["anchor_transaction_id"] if unit == "anchor_transaction_id"
                                      else g["date_block"]) for g in true_groups], dtype=object)
        all_keys = np.unique(np.r_[union_keys, group_cluster])
        key_index = {key: i for i, key in enumerate(all_keys)}
        candidate_clusters = np.array([key_index[str(k)] for k in keys])
        truth_clusters = np.array([key_index[str(k)] for k in group_cluster])
        auto = probs >= high
        review = (probs >= low) & ~auto
        fp_counts = np.bincount(candidate_clusters, weights=((y == 0) & auto).astype(float), minlength=len(all_keys))
        fn_counts = np.bincount(candidate_clusters, weights=((y == 1) & (probs < low)).astype(float), minlength=len(all_keys))
        review_counts = np.bincount(candidate_clusters, weights=review.astype(float), minlength=len(all_keys))
        tp_counts = np.bincount(candidate_clusters, weights=((y == 1) & auto).astype(float), minlength=len(all_keys))
        true_counts = np.bincount(truth_clusters, minlength=len(all_keys)).astype(float)
        rng = np.random.default_rng(seed + len(result))
        rates, recalls = [], []
        for _ in range(RESAMPLES):
            mult = np.bincount(rng.integers(0, len(all_keys), size=len(all_keys)), minlength=len(all_keys))
            fp = float(np.dot(mult, fp_counts))
            fn = float(np.dot(mult, fn_counts))
            reviews = float(np.dot(mult, review_counts))
            cost = FP_COST * fp + FN_COST * fn + REVIEW_COST * reviews
            denom = float(np.dot(mult, true_counts))
            tp = float(np.dot(mult, tp_counts))
            rates.append(cost * 1000 / source_records)
            recalls.append(tp / denom if denom else 0.0)
        result[unit] = {"cost_per_1000_source_records": np.quantile(rates, [.025, .975]).tolist(),
                        "structural_recall_including_blocking_misses": np.quantile(recalls, [.025, .975]).tolist()}
    result["headline_wider"] = {
        metric: [min(result["anchor_transaction_id"][metric][0], result["14_day_block"][metric][0]),
                 max(result["anchor_transaction_id"][metric][1], result["14_day_block"][metric][1])]
        for metric in result["anchor_transaction_id"]
    }
    return result


def main() -> None:
    # This script intentionally reads only realistic VALIDATION data and the
    # frozen A2 bundle. No test directory or test report is opened.
    frame = pd.read_parquet(BASE / "features.parquet")
    frame.columns = [str(c) for c in frame.columns]
    bundle = joblib.load(ARTIFACT)
    model = bundle["model"]
    features = frame[bundle["feature_cols"]].to_numpy(dtype=np.float64)
    probs = model.predict_proba(features)[:, 1]
    ledger = pd.read_csv(BASE / "ledger.csv")
    settlement = pd.read_csv(BASE / "settlement.csv")
    source_records = len(ledger) + len(settlement)

    # Independently reconstruct the blocking output on this validation batch.
    v1 = blocking_v1(ledger, settlement)
    v2 = generate_structural_candidates(ledger, settlement)
    generated_groups = build_all_candidate_groups(v1, v2)
    generated = {ids_key(g.ledger_ids, g.settlement_ids) for g in generated_groups}
    # Compute approximate 14-day blocks for all validation candidates from
    # their member record dates; this is a resampling unit only.
    date_map = {**ledger.set_index("ledger_id").txn_date.astype(str).to_dict(),
                **settlement.set_index("settlement_id").txn_date.astype(str).to_dict()}
    all_dates = pd.to_datetime(list(date_map.values()))
    origin = all_dates.min()
    frame["date_block"] = [
        int((min(pd.to_datetime([date_map[x] for x in
                                (string_ids(row.ledger_public_id) + string_ids(row.settlement_public_id))])
                 ) - origin).days // 14)
        for row in frame.itertuples(index=False)
    ]
    row_lookup = {}
    for i, row in frame.iterrows():
        key = ("|".join(sorted(string_ids(row.ledger_public_id))),
               "|".join(sorted(string_ids(row.settlement_public_id))))
        row_lookup[key] = (row, float(probs[i]))

    truth_map = json.loads((BASE / "_hidden_match_map.json").read_text(encoding="utf-8"))
    truth = []
    blocking_misses = {typ: [] for typ in TYPES}
    led_index = ledger.set_index("ledger_id")
    stl_index = settlement.set_index("settlement_id")
    for match in truth_map:
        lids, sids = match["ledger_ids"], match["settlement_ids"]
        if len(lids) == 1 and len(sids) == 1:
            continue
        if len(lids) == 1:
            typ = "one_to_many"
        elif len(sids) == 1:
            typ = "many_to_one"
        else:
            continue
        key = ids_key(lids, sids)
        generated_here = key in generated
        row_prob = row_lookup.get(key)
        if generated_here and row_prob is None:
            raise RuntimeError(f"Generated true group absent from cached feature frame: {key}")
        if not generated_here:
            outcome, row, probability = "not_generated", None, None
        else:
            row, probability = row_prob
            if probability < LOW:
                outcome = "below_low"
            elif probability < HIGH:
                outcome = "review"
            else:
                outcome = "above_high"
        ids = lids + sids
        date = min(pd.to_datetime([date_map[x] for x in ids]))
        date_span = int((max(pd.to_datetime([date_map[x] for x in ids])) - date).days)
        if not generated_here:
            ledger_total = float(led_index.loc[lids, "amount"].sum())
            settlement_total = float(stl_index.loc[sids, "amount"].sum())
            single_side = ledger_total if len(lids) == 1 else settlement_total
            amount_residual = abs(ledger_total - settlement_total)
            tolerance = max(abs(single_side) * RELATIVE_TOLERANCE, ABSOLUTE_TOLERANCE_FLOOR)
            reasons = []
            if date_span > DATE_WINDOW_DAYS:
                reasons.append("outside_date_window")
            if amount_residual > tolerance:
                reasons.append("outside_amount_tolerance")
            if not reasons:
                reasons.append("other_blocking_enumeration_constraint")
            blocking_misses[typ].append({
                "ground_truth_transaction_ids": match["gt_txn_id"],
                "ledger_ids": lids, "settlement_ids": sids,
                "date_span_days": date_span,
                "absolute_amount_residual": amount_residual,
                "relative_amount_residual_to_single_side": amount_residual / max(abs(single_side), 1e-12),
                "accepted_tolerance": tolerance, "reason": reasons,
            })
        truth.append({"key": key, "relationship_type": typ, "group_size": max(len(lids), len(sids)),
                      "anchor_transaction_id": str(match["gt_txn_id"]), "date_block": int((date-origin).days // 14),
                      "outcome": outcome, "row": row, "probability": probability})

    # Verify independent reconstruction against positive labels in the feature cache.
    cached_positive_structural = set()
    for _, row in frame[(frame.label == 1) & frame.relationship_type.isin(TYPES)].iterrows():
        cached_positive_structural.add(("|".join(sorted(string_ids(row.ledger_public_id))),
                                        "|".join(sorted(string_ids(row.settlement_public_id)))))
    generated_truth = {t["key"] for t in truth if t["outcome"] != "not_generated"}
    if generated_truth != cached_positive_structural:
        raise RuntimeError(f"Independent truth/blocking reconstruction differs from positive cache: "
                           f"missing={len(generated_truth-cached_positive_structural)} "
                           f"extra={len(cached_positive_structural-generated_truth)}")

    result = {
        "schema_version": 1,
        "scope": "Validation only; frozen realistic-trained A2 model; no test data/reports read; no model or policy changes.",
        "validation_split": str(BASE.relative_to(ROOT)),
        "artifact": str(ARTIFACT.relative_to(ROOT)),
        "thresholds": {"low": LOW, "high": HIGH},
        "feature_representation_limitations": [
            "The model receives group_size and structural-potential flags, but not relationship_type as a directional categorical feature.",
            "Amount residual is aggregated over group totals; the feature schema has no member-wise residual distribution.",
            "Reference and similarity evidence is max-aggregated across member pairs, without member coverage counts.",
        ],
        "proposals_not_implemented": [
            {"proposal": "Add directional structural features and member-level evidence coverage.",
             "measure_before_adoption": "Compare structural per-type PR-AUC, calibration, recall, false-auto rate and policy cost with grouped date-band validation and a new untouched test batch."},
            {"proposal": "Evaluate separate structural LOW/HIGH thresholds.",
             "measure_before_adoption": "Use nested or bootstrap validation to quantify cost, recall, review rate and threshold stability; confirm once on a new test batch because per-type thresholds are selected and assessed on the same validation set here."},
            {"proposal": "Review structural blocking enumeration and date-window behavior.",
             "measure_before_adoption": "Classify missed true groups by window/tolerance cause, then measure blocking recall, candidate growth, runtime and peak memory across the density sweep before changing the blocking policy."},
        ],
        "bootstrap": {"resamples": RESAMPLES, "units": ["anchor transaction ID", "14-day date block"],
                      "seed": BOOT_SEED, "candidate_dependence_note": "Candidates sharing source records are dependent; date blocks are a robustness unit."},
        "source_records": source_records,
        "blocking_reconstruction": {"v1_pair_count": len(v1), "v2_structural_group_count": len(v2),
                                    "combined_unique_groups": len(generated_groups),
                                    "cached_feature_candidates": len(frame),
                                    "positive_cache_equivalence": True,
                                    "v2_semantics": {"date_window_days": DATE_WINDOW_DAYS,
                                                     "relative_tolerance": RELATIVE_TOLERANCE,
                                                     "absolute_tolerance_floor": ABSOLUTE_TOLERANCE_FLOOR},
                                    "missed_true_structural_groups": blocking_misses},
        "by_relationship_type": {},
    }
    for ti, typ in enumerate(TYPES):
        rows = [row for row in truth if row["relationship_type"] == typ]
        n = len(rows)
        counts = {outcome: sum(row["outcome"] == outcome for row in rows)
                  for outcome in ("not_generated", "below_low", "review", "above_high")}
        outcome_rows = [{"anchor_transaction_id": row["anchor_transaction_id"],
                         "date_block": row["date_block"], "outcome": row["outcome"]} for row in rows]
        positive_mask = frame.relationship_type.astype(str).to_numpy() == typ
        auc = auc_cis(frame, probs, positive_mask, BOOT_SEED + ti * 20)
        group_summaries = {}
        for outcome in ("below_low", "review"):
            miss = [r for r in rows if r["outcome"] == outcome]
            if not miss:
                group_summaries[outcome] = {"n": 0}
                continue
            fs = [r["row"] for r in miss]
            ps = np.array([r["probability"] for r in miss], dtype=float)
            group_summaries[outcome] = {
                "n": len(miss),
                "group_size_counts": {str(size): sum(r["group_size"] == size for r in miss) for size in (2, 3)},
                "absolute_amount_residual": summary(np.array([float(r.abs_amount_diff) for r in fs])),
                "relative_amount_residual": summary(np.array([float(r.relative_amount_diff) for r in fs])),
                "date_span_days": summary(np.array([float(r.date_diff_days) for r in fs])),
                "reference_signal": {
                    "exact_match_count": int(sum(bool(r.reference_exact_match) for r in fs)),
                    "substring_overlap_count": int(sum(bool(r.reference_substring_overlap) for r in fs)),
                    "both_references_missing_count": int(sum(bool(r.reference_both_missing) for r in fs)),
                    "similarity": summary(np.array([float(r.reference_similarity) for r in fs])),
                },
                "vendor_similarity": summary(np.array([float(r.vendor_token_set_similarity) for r in fs])),
                "description_embedding_similarity": summary(np.array([float(r.description_embedding_cosine_similarity) for r in fs])),
                "candidate_degree_features": {
                    name: summary(np.array([float(getattr(r, name)) for r in fs]))
                    for name in ("candidate_count_for_ledger", "candidate_count_for_settlement", "competing_candidate_count")
                },
                "structural_potential_flag_counts": {
                    name: int(sum(bool(getattr(r, name)) for r in fs))
                    for name in ("is_potential_one_to_many", "is_potential_many_to_one")
                },
                "probability": summary(ps),
                "weak_or_absent_signal_counts": {
                    "no_exact_or_substring_reference": int(sum(not r.reference_exact_match and not r.reference_substring_overlap for r in fs)),
                    "both_references_missing": int(sum(bool(r.reference_both_missing) for r in fs)),
                    "vendor_token_set_below_0_5": int(sum(float(r.vendor_token_set_similarity) < .5 for r in fs)),
                    "relative_amount_residual_above_3pct": int(sum(float(r.relative_amount_diff) > .03 for r in fs)),
                    "date_span_over_4_days": int(sum(float(r.date_diff_days) > 4 for r in fs)),
                },
            }
        thresholds = np.unique(np.r_[np.arange(.01, 1, .01), 1/3, .90])
        type_mask = frame.relationship_type.astype(str).to_numpy() == typ
        type_frame = frame.loc[type_mask].reset_index(drop=True)
        type_probs = probs[type_mask]
        true_by_key = {r["key"]: r for r in rows}
        missing = counts["not_generated"]
        best = None
        for low in thresholds:
            for high in thresholds[thresholds > low]:
                m = policy_metrics(type_frame, type_probs, float(low), float(high), missing, source_records)
                type_y = type_frame.label.to_numpy(dtype=np.int8)
                auto = type_probs >= high
                structural_recall = (int(((type_y == 1) & auto).sum()) / max(n, 1))
                m["structural_recall_including_blocking_misses"] = structural_recall
                score = (m["cost_units"], int(((type_probs >= low) & (type_probs < high)).sum()), -float(high), float(low))
                if best is None or score < best[0]:
                    best = (score, m)
        global_metrics = policy_metrics(type_frame, type_probs, LOW, HIGH, missing, source_records)
        auto_true = int(((type_frame.label.to_numpy(dtype=np.int8) == 1) & (type_probs >= HIGH)).sum())
        global_metrics["structural_recall_including_blocking_misses"] = auto_true / max(n, 1)
        true_type_rows = [r for r in rows]
        global_metrics["ci95"] = policy_bootstrap_ci(type_frame, type_probs, LOW, HIGH,
                                                     true_type_rows, source_records,
                                                     BOOT_SEED + ti * 30)
        best[1]["ci95"] = policy_bootstrap_ci(type_frame, type_probs,
                                              best[1]["low"], best[1]["high"],
                                              true_type_rows, source_records,
                                              BOOT_SEED + ti * 30 + 10)
        result["by_relationship_type"][typ] = {
            "n_true_structural_groups": n,
            "outcome_counts": counts,
            "outcome_rates": {k: v / n for k, v in counts.items()},
            "outcome_rate_ci95": bootstrap_rates(outcome_rows, BOOT_SEED + ti * 10),
            "roc_and_probability_separation": auc,
            "missed_or_reviewed_group_diagnostics": group_summaries,
            "theoretical_global_policy": global_metrics,
            "validation_selected_per_type_pair_descriptive_only": best[1],
        }

    OUT.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(OUT.relative_to(ROOT)), "scope": result["scope"],
                      "blocking_reconstruction": result["blocking_reconstruction"],
                      "summary": {typ: {"n": data["n_true_structural_groups"],
                                        "outcomes": data["outcome_counts"],
                                        "rates": data["outcome_rates"],
                                        "auc": data["roc_and_probability_separation"]["roc_auc"],
                                        "per_type_policy": data["validation_selected_per_type_pair_descriptive_only"]}
                                  for typ, data in result["by_relationship_type"].items()}}, indent=2))


if __name__ == "__main__":
    main()
