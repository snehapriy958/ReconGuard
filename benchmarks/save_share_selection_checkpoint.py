"""Preserve the observed enriched-test share trial before subsequent regeneration."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "reports/benchmarks/a2_independent_batches.json"
output = ROOT / "reports/benchmarks/a2_structural_share_selection.json"
source_report = json.loads(source.read_text(encoding="utf-8"))
trial = next((x for x in source_report["splits"]
              if x.get("dataset") == "structural_enriched" and x.get("split") == "test"
              and x.get("structural_share") == 0.24), None)
if output.exists():
    report = json.loads(output.read_text(encoding="utf-8"))
elif trial is not None:
    report = {"root_seed": source_report["root_seed"], "trial_data_source": str(source.relative_to(ROOT)),
          "selection_target": "at least 300 blocked positive candidate groups in each structural relationship type",
          "trials": [{"structural_share": 0.24, "test_positive_groups_by_type": trial["positive_groups_by_type"],
                      "test_candidates": trial["candidate_balance"]["candidate_groups"],
                      "candidate_positive_rate": trial["candidate_balance"]["positive_rate"],
                      "meets_target": all(trial["positive_groups_by_type"][typ] >= 300
                          for typ in ("one_to_many", "many_to_one"))}],
          "selected_share": None, "status": "awaiting share 0.26 measurement"}
else:
    raise SystemExit("No saved 0.24 trial checkpoint was found")
trial_026 = next((x for x in source_report["splits"]
                  if x.get("dataset") == "structural_enriched" and x.get("split") == "test"
                  and x.get("structural_share") == 0.26), None)
if trial_026 is not None:
    passed = all(trial_026["positive_groups_by_type"][typ] >= 300
                 for typ in ("one_to_many", "many_to_one"))
    report["trials"].append({"structural_share": 0.26,
        "test_positive_groups_by_type": trial_026["positive_groups_by_type"],
        "test_candidates": trial_026["candidate_balance"]["candidate_groups"],
        "candidate_positive_rate": trial_026["candidate_balance"]["positive_rate"],
        "meets_target": passed})
    report["selected_share"] = 0.26 if passed else None
    report["status"] = "selected" if passed else "target not met"
output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
print(f"Saved measured share 0.24 checkpoint to {output}")
