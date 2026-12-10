"""Render the README model-results section exclusively from benchmark JSON."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- BEGIN GENERATED A2 MODEL RESULTS -->"
END = "<!-- END GENERATED A2 MODEL RESULTS -->"

def fmt(value):
    return f"{value:.4f}"

def metric_cell(section, metric):
    ci = section[f"{metric}_headline_ci95"]
    return f"{fmt(section[metric])} ({fmt(ci[0])}–{fmt(ci[1])})"

def main():
    report = json.loads((ROOT / "reports/benchmarks/model_large_scale.json").read_text(encoding="utf-8"))
    rows = []
    for dataset, data in report["datasets"].items():
        summary = data["before_after_comparison_by_relationship_type"]["overall"]
        for key, label in (("v1_fallback_ngram_features", "v1 (labeled pool, class-imbalanced; fallback n-gram)"),
                           ("a2_ngram", "A2 n-gram"), ("a2_minilm", "A2 MiniLM")):
            item = summary[key]
            rows.append(f"| {dataset} | {label} | {item['n']} | {item['positives']} | " +
                        " | ".join(metric_cell(item, m) for m in ("precision","recall","f1","roc_auc","pr_auc","brier","ece")) + " |")
    type_rows = []
    for dataset, data in report["datasets"].items():
        for rel, human in (("one_to_one","1:1"),("one_to_many","1:N"),("many_to_one","N:1")):
            for key, label in (("v1_fallback_ngram_features","v1 n-gram"),("a2_ngram","A2 n-gram"),("a2_minilm","A2 MiniLM")):
                item = data["before_after_comparison_by_relationship_type"][rel][key]
                type_rows.append(f"| {dataset} | {human} | {label} | {item['n']} | {item['positives']} | " +
                                 " | ".join(metric_cell(item, m) for m in ("precision","recall","f1","roc_auc","pr_auc","brier","ece")) + " |")
    history = report["historical_v1"]
    hrows = "\n".join(f"| {m} | {history['n']} | {fmt(v['value'])} ({fmt(v['headline_ci95'][0])}–{fmt(v['headline_ci95'][1])}) |" for m,v in history["metrics"].items())
    throughput = report["inference_throughput"]
    throughput_rows = []
    for item in throughput["results"]:
        throughput_rows.append(f"| {item['candidate_groups']} | {item['feature_extraction_seconds']:.3f} | {item['feature_seconds_per_10k']:.3f} | {item['scoring_seconds']['A2_ngram']:.4f} | {item['scoring_seconds']['A2_MiniLM']:.4f} | {item['peak_rss_mb']:.1f} |")
    full_projection = throughput["projected_feature_extraction_seconds_for_20k_transactions"]
    largest = throughput["results"][-1]
    scorer_slowest = max(largest["scoring_seconds"].values())
    lines = [START,
        "The following results are generated from `reports/benchmarks/model_large_scale.json`. Intervals are the wider of 1,000 anchor-transaction and 1,000 contiguous 14-day date-block bootstrap intervals. Test batches were evaluated once per dataset/backend; override flags were false.",
        "",
        "| Dataset | Model | n | Positive | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|", *rows,
        "", "Per relationship type:", "",
        "| Dataset | Type | Model | n | Positive | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|", *type_rows,
        "", "Historical v1 result on the original labeled pool (class-imbalanced), evaluated at probability threshold 0.5:", "",
        f"n={history['n']}, positives={history['positives']}, negatives={history['negatives']}.", "",
        "| Metric | n | Value (95% CI) |", "|---|---:|---:|", *hrows.splitlines(),
        "", "Inference throughput on deterministic candidate subsets with n-gram feature extraction:", "",
        "| Candidate groups | Feature seconds | Feature sec/10k | A2 n-gram score sec | A2 MiniLM score sec | Peak RSS (MB) |",
        "|---:|---:|---:|---:|---:|---:|", *throughput_rows,
        f"Feature extraction was the measured bottleneck: at {largest['candidate_groups']} groups it took {largest['feature_extraction_seconds']:.3f} seconds, while the slower model scorer took {scorer_slowest:.4f} seconds. Linear extrapolation from that feature rate projects {full_projection:.1f} seconds to extract features for the realistic 20,000-transaction candidate set ({throughput['realistic_20k_transaction_candidate_groups']} groups); this is a projection, not a full observed-batch run.",
        "", "The selected calibration was `none` for both datasets. Thresholds and costs come from validation only; the realistic and enriched thresholds differ substantially. The enriched test has lower precision than realistic, and its reported source-record conflict fraction remains nonzero. See the JSON for threshold stability, false-positive counts and exact auto-match precision bounds, conflict counts, three-way policy costs, split balance, fold purge counts, and backend fingerprints.",
        "", "Regenerate with `python benchmarks/assemble_model_large_scale.py --seed 42` followed by `python benchmarks/render_model_large_scale_readme.py`.", END]
    section = "\n".join(lines)
    path = ROOT / "README.md"
    text = path.read_text(encoding="utf-8")
    start_pos, end_pos = text.index("## Model metrics"), text.index("## Tech stack")
    text = text[:start_pos] + "## Model metrics\n\n" + section + "\n\n" + text[end_pos:]
    path.write_text(text, encoding="utf-8", newline="")
    print(section)

if __name__ == "__main__":
    main()
