"""Model evaluation service for ReconGuard.

Reads static, precomputed held-out evaluation reports and current benchmark
reports. This service remains strictly read-only.
This service is strictly READ-ONLY:
- Does NOT trigger training
- Does NOT execute inference or modify model artifacts
- Uses fixed, controlled paths (no arbitrary file path access)
"""

import json
from pathlib import Path
from typing import Any, Optional
from fastapi import HTTPException

REPORTS_DIR = Path(__file__).resolve().parent.parent.parent / "reports" / "phase4"
BENCHMARKS_DIR = REPORTS_DIR.parent / "benchmarks"
ROOT_DIR = REPORTS_DIR.parent.parent


def _load_json(file_path: Path) -> Optional[Any]:
    if not file_path.exists() or not file_path.is_file():
        return None
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def get_model_evaluation_data() -> dict[str, Any]:
    """Load and aggregate the canonical Phase 4 evaluation report artifacts."""
    test_eval_path = REPORTS_DIR / "final_held_out_test_evaluation.json"
    if not test_eval_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Model evaluation artifacts not found in reports/phase4/",
        )

    test_eval = _load_json(test_eval_path)
    if not test_eval:
        raise HTTPException(
            status_code=500,
            detail="Failed to parse final held out test evaluation artifact.",
        )

    calib_eval = _load_json(REPORTS_DIR / "calibration_report.json") or {}
    policy_eval = _load_json(REPORTS_DIR / "threshold_policy_selected.json") or {}
    current_policy_config = _load_json(ROOT_DIR / "configs" / "threshold_policy.json") or {}
    importance_eval = _load_json(REPORTS_DIR / "lightgbm_feature_importance.json") or []
    label_assembly = _load_json(REPORTS_DIR / "unified_label_assembly_report.json") or {}

    def_metrics = test_eval.get("final_metrics_default_threshold", {})
    cm = def_metrics.get("confusion_matrix", {})
    tp = cm.get("tp", 0)
    tn = cm.get("tn", 0)
    fp = cm.get("fp", 0)
    fn = cm.get("fn", 0)
    total_test = tp + tn + fp + fn

    accuracy = round((tp + tn) / total_test, 4) if total_test > 0 else 0.0

    selected_policy = policy_eval.get("selected_policy", {})
    cost_assumptions = policy_eval.get("cost_assumptions", {})

    # Top features (top 8 by gain)
    top_features = []
    if isinstance(importance_eval, list):
        for item in importance_eval[:8]:
            top_features.append({
                "feature": item.get("feature", ""),
                "importance_gain": item.get("gain", 0.0),
                "split_count": item.get("split_count", 0),
            })

    dataset_info = label_assembly.get("test", {})

    response = {
        "model": {
            "name": "LightGBM Classifier (Calibrated)",
            "model_type": "lightgbm",
            "version": "phase4_final",
            "features_count": len(importance_eval) if isinstance(importance_eval, list) else 22,
            "bundle_file": "models/reconlens_phase4_final.joblib",
            "threshold_policy": {
                "low_threshold": selected_policy.get("low", current_policy_config.get("low_threshold")),
                "high_threshold": selected_policy.get("high", current_policy_config.get("high_threshold")),
                "fp_cost": cost_assumptions.get("FP_COST", 10),
                "fn_cost": cost_assumptions.get("FN_COST", 3),
                "review_cost": cost_assumptions.get("REVIEW_COST", 1),
            },
            "top_features": top_features,
        },
        "dataset": {
            "name": "Unified Recon Dataset (Pairwise + Structural)",
            "split": "test",
            "sample_count": total_test,
            "positive_count": tp + fn,
            "negative_count": tn + fp,
            "positive_rate": round((tp + fn) / total_test, 4) if total_test > 0 else 0.0,
            "by_relationship_type": dataset_info.get("by_relationship_type", {}),
            "training_samples": label_assembly.get("train", {}).get("total", 3378),
            "validation_samples": label_assembly.get("val", {}).get("total", 151),
        },
        "metrics": {
            "accuracy": accuracy,
            "precision": def_metrics.get("precision", 0.0),
            "recall": def_metrics.get("recall", 0.0),
            "f1": def_metrics.get("f1", 0.0),
            "roc_auc": def_metrics.get("roc_auc", 0.0),
            "pr_auc": def_metrics.get("pr_auc", 0.0),
        },
        "confusion_matrix": {
            "true_positive": tp,
            "true_negative": tn,
            "false_positive": fp,
            "false_negative": fn,
            "total": total_test,
        },
        "class_metrics": test_eval.get("by_relationship_type", {}),
        "routing_policy_results": test_eval.get("three_way_policy_applied_to_test", {}),
        "calibration": {
            "method": calib_eval.get("calibration_method", "sigmoid"),
            "val_fit_samples": calib_eval.get("val_fit_n", 75),
            "val_eval_samples": calib_eval.get("val_eval_n", 76),
            "brier_score_before": calib_eval.get("brier_score_before", 0.0),
            "brier_score_after": calib_eval.get("brier_score_after", 0.0),
            "brier_improved": calib_eval.get("brier_improved", False),
            "notes": calib_eval.get("note_on_brier_comparison", ""),
            "methodology_note": calib_eval.get("methodology_note", ""),
            "reliability_before": calib_eval.get("reliability_before_calibration", []),
            "reliability_after": calib_eval.get("reliability_after_calibration", []),
        },
        "notes": [
            "Offline test evaluation was conducted on a held-out test split of 100 candidate groups and evaluated exactly once.",
            "Small evaluation sample size: structural classes have limited test samples (n=11 for one-to-many, n=6 for many-to-one).",
            "High test precision (100%) on the test split should be interpreted alongside the small test size and offline domain conditions.",
            "Calibration: Platt/Sigmoid scaling preserves 121 continuous probability values; Brier score increases slightly (0.00355 to 0.00714) due to probability smoothing over a sharp step-function.",
            "Comparison: Phase 4 unified test set (100 rows) is not directly comparable to Phase 3 pairwise-only test set (83 rows) due to the addition of complex multi-record groups."
        ],
    }
    baseline = _load_json(BENCHMARKS_DIR / "baselines.json") or {}
    large_scale = _load_json(BENCHMARKS_DIR / "model_large_scale.json") or {}
    density = _load_json(BENCHMARKS_DIR / "density_sweep.json") or {}
    if not baseline or not large_scale or not density:
        raise HTTPException(status_code=404, detail="Current A2 benchmark reports are missing from reports/benchmarks/")

    def system_summary(dataset_key: str, system_key: str) -> dict[str, Any]:
        result = baseline["datasets"][dataset_key]["systems"][system_key]
        overall = result["overall"]
        policy = result["policy"]
        metrics = {key: overall[key] for key in ("n_candidates", "positives", "negatives", "precision", "recall", "f1", "ci95")}
        metrics["cost_per_1000_source_records"] = overall["cost_per_1000_source_records"]
        metrics["cost_ci95"] = overall["ci95"]["cost_per_1000_source_records"]["headline_wider"]
        metrics["auto_match_precision"] = overall["auto_match_precision"]
        metrics["false_positives_auto"] = overall["false_positives_auto"]
        metrics["auto_match_fdr_upper_95_one_sided_clopper_pearson"] = overall[
            "auto_match_fdr_upper_95_one_sided_clopper_pearson"]
        metrics["review_rate"] = overall["review_rate"]
        metrics["policy_outcomes"] = policy["outcomes"]
        metrics["per_relationship_type"] = {
            rel: {"n_candidates": item["n_candidates"], "positives": item["positives"],
                  "recall": item["recall"], "recall_ci95": item["ci95"]["recall"]["headline_wider"],
                  "precision": item["precision"], "f1": item["f1"]}
            for rel, item in result["by_relationship_type"].items()
        }
        return metrics

    datasets = {}
    a2_policy = baseline["datasets"]["realistic"]["systems"]["chosen_a2"]["config"]
    for dataset_key in ("realistic", "structural_enriched"):
        current = baseline["datasets"][dataset_key]
        datasets[dataset_key] = {
            "seed": current["seed"], "candidate_groups": current["candidate_groups"],
            "source_records": current["source_records"], "positives": current["positives"],
            "positive_rate": current["positive_rate"],
            "chosen_a2": system_summary(dataset_key, "chosen_a2"),
            "frozen_v1": system_summary(dataset_key, "frozen_v1"),
        }
    crossing = density.get("interpolated_candidate_load_crossings", {}).get("50", {})
    response["benchmark_summary"] = {
        "report": "reports/benchmarks/baselines.json",
        "a2_report": "reports/benchmarks/model_large_scale.json",
        "historical_v1_label": large_scale.get("historical_v1_label", "v1 (labeled pool, class-imbalanced)"),
        "test_protocol": baseline.get("test_batch_statement", ""),
        "bootstrap_resamples": baseline.get("methodology", {}).get("bootstrap_resamples", 1000),
        "headline_ci": baseline.get("methodology", {}).get("headline_ci", "wider 95% interval"),
        "a2_thresholds": {"low": a2_policy["low"], "high": a2_policy["high"]},
        "datasets": datasets,
        "caveats": [
            "Synthetic data only; results do not establish performance on real customer distributions.",
            f"On this host, candidate load stays under 50 per record up to about {crossing.get('records_per_window')} records per 4-day window (interpolated density sweep).",
            "Structural recall is lower than 1:1 recall; inspect the per-type intervals before enabling unattended structural matching.",
            "The displayed frozen v1 is labeled pool, class-imbalanced; its comparison is not a like-for-like training prior.",
            "The first A2 test batches informed threshold diagnosis. Current baseline comparison values use the later B2 test batches listed above.",
        ],
    }
    return response
