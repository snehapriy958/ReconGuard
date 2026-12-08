"""Assemble A2 benchmark evidence from generated batch/model JSON reports."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports/benchmarks"
MINILM = "sentence-transformers/all-MiniLM-L6-v2"

def read(name):
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    batches = read("a2_independent_batches.json")
    ngram_batches = read("a2_independent_batches_ngram.json")
    legacy = read("legacy_v1_labeled_pool.json")
    datasets = {}
    for dataset in ("realistic", "structural_enriched"):
        train = read(f"a2_training_{dataset}_seed{args.seed}.json")
        cal = read(f"a2_calibration_{dataset}_seed{args.seed}.json")
        test_mini = read(f"a2_test_{dataset}_seed{args.seed}.json")
        train_ng = read(f"a2_training_{dataset}_seed{args.seed}_ngram.json")
        cal_ng = read(f"a2_calibration_{dataset}_seed{args.seed}_ngram.json")
        test_ng = read(f"a2_test_{dataset}_seed{args.seed}_ngram.json")
        split_rows = [x for x in batches["splits"] if x["dataset"] == dataset]
        split_ng = [x for x in ngram_batches["splits"] if x["dataset"] == dataset]
        split_by_name = {x["split"]: x for x in split_ng}
        comparisons = {}
        for type_name in ("overall", "one_to_one", "one_to_many", "many_to_one"):
            def values(source, model):
                return (source["models"][model]["overall"] if type_name == "overall" else
                        source["models"][model]["by_relationship_type"][type_name])
            v1 = values(test_ng, "v1_frozen")
            ng = values(test_ng, "A2")
            mi = values(test_mini, "A2")
            metric_names = ("precision", "recall", "f1", "roc_auc", "pr_auc", "brier", "ece")
            comparisons[type_name] = {"v1_fallback_ngram_features": {k: v1[k] for k in
                ("n", "positives", "negatives", *metric_names, *(f"{m}_headline_ci95" for m in metric_names))},
                "a2_ngram": {k: ng[k] for k in
                ("n", "positives", "negatives", *metric_names, *(f"{m}_headline_ci95" for m in metric_names))},
                "a2_minilm": {k: mi[k] for k in
                ("n", "positives", "negatives", *metric_names, *(f"{m}_headline_ci95" for m in metric_names))}}
        datasets[dataset] = {
            "structural_share": split_rows[0]["structural_share"],
            "split_counts_and_candidate_balance": split_rows,
            "ngram_feature_extraction_seconds_by_split": {x["split"]: x.get("feature_extraction_seconds") for x in split_ng},
            "minilm_feature_extraction_seconds_by_split": {x["split"]: x.get("feature_extraction_seconds") for x in split_rows},
            "training": {"minilm": train, "ngram_ablation": train_ng},
            "calibration_and_threshold_selection": {"minilm": cal, "ngram_ablation": cal_ng},
            "one_shot_test_evaluation": {"minilm": test_mini, "ngram_ablation_and_backend_matched_v1": test_ng},
            "before_after_comparison_by_relationship_type": comparisons,
            "auto_match": {"minilm": test_mini["models"]["A2"]["policy"],
                           "ngram": test_ng["models"]["A2"]["policy"],
                           "v1_fallback_ngram": test_ng["models"]["v1_frozen"]["policy"]},
            "conflicts": {"minilm": test_mini["models"]["A2"]["conflicts"],
                          "ngram": test_ng["models"]["A2"]["conflicts"],
                          "resolution": test_mini["conflict_resolution_note"]}}
    out = {"schema_version": 1, "seed": args.seed,
        "methodology": {"validation_used_for_calibration_and_threshold_selection_only": True,
          "test_runs": "One run per dataset and feature backend; all allow_repeat_override flags false.",
          "bootstrap_resamples": 1000, "bootstrap_units": ["anchor ground-truth transaction ID", "contiguous 14-day date band"],
          "headline_ci": "Wider envelope of the two bootstrap intervals.",
          "candidate_dependency_note": "Candidate rows sharing source records or transactions are dependent; both anchor and time-block bootstrap intervals are retained.",
          "class_weighting": None, "resampling": None},
        "embedding_backends": {"a2_minilm": train_backend_fingerprint(datasets),
                                "v1_and_a2_ngram": "fallback_ngram_hash"},
        "datasets": datasets,
        "inference_throughput": read("a2_inference_throughput.json"),
        "historical_v1": legacy,
        "historical_v1_label": "v1 (labeled pool, class-imbalanced)",
        "caveats": ["Synthetic data only.", "MiniLM and n-gram feature backends are reported separately; the primary v1 comparison uses v1's own fallback_ngram_hash backend.",
                    "The prior interrupted training attempt made failed Hugging Face HEAD requests; both final training runs used the committed offline enforcement and were rerun."]}
    (REPORTS / "model_large_scale.json").write_text(json.dumps(out, indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"report":"reports/benchmarks/model_large_scale.json","datasets":list(datasets)}))

def train_backend_fingerprint(datasets):
    return datasets["realistic"]["training"]["minilm"]["embedding_backend_fingerprint"]

if __name__ == "__main__":
    main()
