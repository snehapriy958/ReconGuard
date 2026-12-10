"""Refresh extraction-only Step 0 from existing clean test reports."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(Path(__file__).resolve().parent))
from compare_baselines import step0_extract

path=ROOT/'reports/benchmarks/baselines.json'
raw=path.read_text(encoding='utf-8')
if raw.endswith('\\n'):
    raw=raw[:-2]
data=json.loads(raw)
data['step0_existing_clean_json_extraction']=step0_extract()
data['methodology']['rule_design_tradeoffs']='The rule baseline uses only three interpretable candidate-level checks and a finite 48-point grid; it benefits from blocking-derived amount/date signals and may be limited by grid granularity. REVIEW on exactly two passing checks can increase manual work, while choosing a higher vendor threshold can reduce false positives at the cost of recall. Reported results are validation-selected, not test-tuned.'
data['test_evaluated_once_in_baseline_run']=False
data['scoring_attempts']={'realistic':2,'structural_enriched':1}
data['repeat_note']='Initial attempt completed model scoring for realistic, then stopped during paired-CI report assembly with a code error. The retry used --allow-repeat, re-scored realistic, and completed both batches. Final JSON contains only the successful run; realistic candidates were computationally scored twice across attempts.'
path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
print('Refreshed Step 0 from existing clean test JSONs; no model inference performed.')
