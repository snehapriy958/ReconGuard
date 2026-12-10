"""Preserve the original Phase B JSON before its workload-CI correction."""
import json, subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
revision='b584516:reports/benchmarks/baselines.json'
result=subprocess.run(['git','show',revision],cwd=ROOT,capture_output=True,text=True,check=True)
data=json.loads(result.stdout)
data['historical_status']='Superseded: its point workload rates used the full source batch while bootstrap draws included sampled candidate-anchor clusters only. Retained solely to quantify the prior interval discrepancy.'
data['source_git_object']=revision
out=ROOT/'reports/benchmarks/baselines_phase_b1_initial.json'
out.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
print(f'Archived prior JSON to {out.relative_to(ROOT)}')
