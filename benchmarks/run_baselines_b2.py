"""One-command, timeout-bounded regeneration of Phase B2 data and reports."""
from __future__ import annotations
import argparse, os, shutil, subprocess, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]; PY=sys.executable
CASES=(('realistic',20261211,.14,900000),('structural_enriched',20261212,.26,1100000))

def run(command,log_name,timeout):
    log=ROOT/'logs'/log_name; log.parent.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy(); env['HF_HUB_OFFLINE']='1'; env['TRANSFORMERS_OFFLINE']='1'
    with log.open('w',encoding='utf-8') as stream:
        stream.write(f'COMMAND {command!r}\nTIMEOUT_SECONDS {timeout}\nHF_HUB_OFFLINE=1\nTRANSFORMERS_OFFLINE=1\n'); stream.flush()
        try: result=subprocess.run(command,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout,check=False)
        except subprocess.TimeoutExpired:
            stream.write(f'\nTIMED_OUT_SECONDS {timeout}\n'); raise RuntimeError(f'timed out: {log}')
        stream.write(f'\nEXIT_CODE {result.returncode}\n')
        if result.returncode: raise RuntimeError(f'command failed with {result.returncode}; inspect {log}')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--allow-repeat',action='store_true'); args=ap.parse_args()
    archive=ROOT/'reports/benchmarks/baselines_phase_b1.json'; previous=ROOT/'reports/benchmarks/baselines.json'
    if not archive.exists() and previous.exists(): shutil.copy2(previous,archive)
    for dataset,seed,share,offset in CASES:
        label='realistic' if dataset=='realistic' else 'enriched'
        target=ROOT/'data/benchmarks'/f'a2_fresh_{label}_seed{seed}'/'ngram'
        cmd=[PY,str(ROOT/'benchmarks/prepare_a2_batches.py'),'--worker','--dataset',dataset,
             '--split','test','--seed',str(seed),'--share',str(share),'--size','5000',
             '--records-per-day','3','--id-offset',str(offset),'--embedding-backend','fallback_ngram_hash',
             '--data-dir',str(target)]
        run(cmd,f'baselines_b2_prepare_{label}_seed{seed}.log',1800)
    eval_cmd=[PY,str(ROOT/'benchmarks/compare_baselines_b2.py')]
    if args.allow_repeat: eval_cmd.append('--allow-repeat')
    run(eval_cmd,'baselines_b2_evaluation.log',1800)
    run([PY,str(ROOT/'benchmarks/finalize_baselines_b2_report.py')],'baselines_b2_finalize.log',60)
    render_python=shutil.which('python') or PY
    run([render_python,str(ROOT/'benchmarks/render_baselines_b2.py')],'baselines_b2_render.log',300)
    print('PHASE_B2_COMPLETE seeds=20261211,20261212 allow_repeat_override='+str(args.allow_repeat),flush=True)

if __name__=='__main__': main()
