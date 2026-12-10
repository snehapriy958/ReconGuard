"""Attach generation counts to clean A2 test reports without re-scoring candidates."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CASES=(("realistic",20261209),("structural_enriched",20261210))

def main():
    for dataset,seed in CASES:
        label="realistic" if dataset=="realistic" else "enriched"
        root=ROOT/"data/benchmarks"/f"a2_fresh_{label}_seed{seed}"
        generation=json.loads((root/"ngram/_generation_summary.json").read_text(encoding="utf-8"))
        split=json.loads((root/"ngram/split_report.json").read_text(encoding="utf-8"))
        counts=generation["split_by_structural_type"]["test"]
        n=int(generation["n_ground_truth_txns"])
        structural=int(counts["batched_settlement"]+counts["split_settlement"])
        report_path=ROOT/"reports/benchmarks"/f"a2_fresh_test_{dataset}_seed{seed}.json"
        report=json.loads(report_path.read_text(encoding="utf-8"))
        report["generation"]={"transactions":n,"structural_share_requested":report["structural_share_requested"],
          "structural_transactions":structural,"structural_share_actual":structural/n,
          "relationship_type_transactions":counts,"ledger_records":generation["n_ledger_records"],
          "settlement_records":generation["n_settlement_records"],
          "candidate_groups":split["candidate_balance"]["candidate_groups"],
          "positive_candidate_groups":split["candidate_balance"]["positive"],
          "negative_candidate_groups":split["candidate_balance"]["negative"],
          "candidate_positive_rate":split["candidate_balance"]["positive_rate"],
          "records_per_day":split["records_per_day"],"seed":seed,"id_offset":split["id_offset"],
          "ngram_feature_cache_sha256":split["feature_cache_sha256"],
          "minilm_feature_cache_sha256":json.loads((root/"minilm/split_report.json").read_text(encoding="utf-8"))["feature_cache_sha256"]}
        report["confidence_level"]=.95
        report["cost_rate_denominator_source_records"]=1000
        report["first_test_batch_reference"]={"label":"diagnosis-informed first test batch","seed":42,
          "reports":[f"reports/benchmarks/a2_test_{dataset}_seed42.json",f"reports/benchmarks/a2_test_{dataset}_seed42_ngram.json"]}
        report_path.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        print(json.dumps({"report":str(report_path.relative_to(ROOT)),"generation":report["generation"]},indent=2),flush=True)

if __name__=="__main__": main()
