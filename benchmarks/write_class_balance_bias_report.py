"""Write class-balance counts/rates only from the completed v1 readiness report.

This script deliberately does not score the v1 model on pooled cross-split negatives.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "reports/benchmarks/a2_readiness_realistic_20000.json"
output = ROOT / "reports/benchmarks/class_balance_bias.json"
old = json.loads(source.read_text(encoding="utf-8"))
by_split = old["candidate_class_balance"]["by_split_and_type"]
cross = old["candidate_class_balance"]["cross_split_excluded_from_split_class_balance"]
splits = {}
for split, by_type in by_split.items():
    positives = sum(row["positive"] for row in by_type.values())
    negatives = sum(row["negative"] for row in by_type.values())
    count = positives + negatives
    splits[split] = {"blocked_labeled_candidates": count, "positives": positives,
                     "negatives": negatives, "positive_rate": positives / count,
                     "relationship_type_counts": by_type}
cross_counts = {typ: {"positive": row["positive"], "negative": row["negative"],
                      "candidate_count": row["positive"] + row["negative"]}
                for typ, row in cross.items()}
cross_total = sum(row["candidate_count"] for row in cross_counts.values())
all_candidates = sum(row["blocked_labeled_candidates"] for row in splits.values()) + cross_total
all_positives = sum(row["positives"] for row in splits.values()) + sum(x["positive"] for x in cross_counts.values())
report = {"source_report": "reports/benchmarks/a2_readiness_realistic_20000.json",
          "seed": old["seed"], "records_per_day": old["records_per_day"],
          "structural_share": old["structural_share"], "splits": splits,
          "cross_split_candidates_by_type": cross_counts,
          "cross_split_candidate_count": cross_total,
          "all_blocked_candidates": all_candidates,
          "all_blocked_positives": all_positives,
          "all_blocked_negatives": all_candidates - all_positives,
          "all_blocked_positive_rate": all_positives / all_candidates,
          "model_scoring": "not performed; pooled-negative v1 measurement explicitly omitted"}
output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {output}")
