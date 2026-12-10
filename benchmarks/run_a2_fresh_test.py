"""Reproduce both post-choice fresh A2 test batches, scores, and README block.

Each split/backend worker and each one-shot evaluator has its own timeout and log.
"""
from __future__ import annotations
import argparse, os, subprocess, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
CASES=(
  {"dataset":"realistic","label":"realistic","seed":20261209,"share":.14,"id_offset":500000},
  {"dataset":"structural_enriched","label":"enriched","seed":20261210,"share":.26,"id_offset":700000},
)
BACKENDS=("fallback_ngram_hash","sentence-transformers/all-MiniLM-L6-v2")

def run(command,log_path,timeout):
    log=ROOT/log_path; log.parent.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy(); env["HF_HUB_OFFLINE"]="1"; env["TRANSFORMERS_OFFLINE"]="1"
    with log.open('w',encoding='utf-8') as out:
        out.write(f"COMMAND {command!r}\nTIMEOUT_SECONDS {timeout}\nHF_HUB_OFFLINE=1\nTRANSFORMERS_OFFLINE=1\n"); out.flush()
        try: result=subprocess.run(command,cwd=ROOT,env=env,stdout=out,stderr=subprocess.STDOUT,timeout=timeout,check=False)
        except subprocess.TimeoutExpired:
            out.write(f"\nTIMED_OUT_SECONDS {timeout}\n"); raise RuntimeError(f"timed out: {log_path}")
        out.write(f"\nEXIT_CODE {result.returncode}\n")
        if result.returncode: raise RuntimeError(f"command failed with {result.returncode}: {log_path}")

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--allow-repeat',action='store_true'); a=ap.parse_args()
    for case in CASES:
        for backend in BACKENDS:
            bname='ngram' if backend=='fallback_ngram_hash' else 'minilm'
            target=ROOT/'data/benchmarks'/f"a2_fresh_{case['label']}_seed{case['seed']}"/bname
            cmd=[PY,str(ROOT/'benchmarks/prepare_a2_batches.py'),'--worker','--dataset',case['dataset'],
              '--split','test','--seed',str(case['seed']),'--share',str(case['share']),'--size','5000',
              '--records-per-day','3','--id-offset',str(case['id_offset']),'--embedding-backend',backend,
              '--data-dir',str(target)]
            run(cmd,Path('logs')/f"a2_fresh_{case['label']}_{bname}_seed{case['seed']}.log",1800)
        eval_cmd=[PY,str(ROOT/'benchmarks/evaluate_a2_fresh_test.py'),'--dataset',case['dataset'],'--seed',str(case['seed'])]
        if a.allow_repeat: eval_cmd.append('--allow-repeat')
        run(eval_cmd,Path('logs')/f"a2_fresh_evaluation_{case['label']}_seed{case['seed']}.log",1800)
    run([PY,str(ROOT/'benchmarks/attach_a2_fresh_generation_metadata.py')],Path('logs/a2_fresh_attach_metadata.log'),60)
    run([PY,str(ROOT/'benchmarks/render_a2_fresh_readme.py')],Path('logs/a2_fresh_render_readme.log'),60)
    print('FRESH_A2_REPRODUCTION_COMPLETE seeds=20261209,20261210 allow_repeat_override='+str(a.allow_repeat),flush=True)

if __name__=='__main__': main()
