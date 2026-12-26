"""Generate detailed baselines docs, README summary and PNG charts from JSON."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/'reports/benchmarks/baselines.json'
SYSTEMS=('exact_reference_join','rule_based','logistic_regression','lightgbm_uncalibrated_0_5','chosen_a2')
TYPES=('one_to_one','one_to_many','many_to_one')
NAMES={'exact_reference_join':'Exact reference join','rule_based':'Rule-based','logistic_regression':'Logistic regression','lightgbm_uncalibrated_0_5':'LightGBM at 0.50','chosen_a2':'Chosen A2'}
TYPE_NAMES={'one_to_one':'1:1','one_to_many':'1:N','many_to_one':'N:1'}

def f(x): return f'{x:.4f}'
def ci(m,k='cost_per_1000_source_records'):
    a=m['ci95'][k]['headline_wider']; return f'[{f(a[0])}, {f(a[1])}]'

def main():
    d=json.loads(REPORT.read_text(encoding='utf-8')); assets=ROOT/'docs/assets'; assets.mkdir(parents=True,exist_ok=True)
    details=['# Baselines and business impact','',
      'Generated from `reports/benchmarks/baselines.json`. Test candidates are the two clean fresh batches; all rule tuning and LR fitting/calibration use only validation/train/calibration. Intervals use 1,000 anchor-transaction and 1,000 14-day-block resamples; the wider interval is shown.','']
    details += ['## Reproduction','',
      'With the Phase A2 train/calibration/validation feature caches and the two clean test caches present, run `python benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/phase_b_baselines.log -- .venv/Scripts/python.exe benchmarks/compare_baselines.py`. The one-shot guard rejects an existing run; for an explicitly logged repeat use `--allow-repeat`. Then regenerate docs and charts with `python benchmarks/run_bounded.py --timeout-seconds 300 --log logs/render_baselines.log -- python benchmarks/render_baselines.py`. The chart renderer needs the pinned matplotlib dependency in `requirements.txt`.','']
    if d.get('repeat_note'): details += ['**Scoring-attempt note:** '+d['repeat_note'],'']
    details += ['## Step 0: extracted prior clean-test results','',
      'These values were extracted from the existing clean fresh-test JSONs. The prior JSONs contain aggregate and type metrics but do not retain chosen-A2 candidate-level false-positive probabilities; those are listed below from the paired scoring output.','',
      '| Dataset | System | Type | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | Cost / 1,000 source records (95% CI) |','|---|---|---|---:|---:|---:|---:|']
    for ds, systems in d['step0_existing_clean_json_extraction'].items():
        for system, cohorts in systems.items():
            if system=='candidate_fp_probability_rows_in_prior_json' or system=='prior_report': continue
            title='Frozen v1' if system=='frozen_v1' else 'Chosen A2'
            for cohort,m in cohorts.items():
                t='overall' if cohort=='overall' else TYPE_NAMES[cohort]
                pc=m['ci95']['precision']['headline_wider']; rc=m['ci95']['recall']['headline_wider']; fc=m['ci95']['f1']['headline_wider']; cc=m['cost_ci95']['headline_wider']
                details.append(f'| {ds} | {title} | {t} | {f(m["precision"])} [{f(pc[0])}, {f(pc[1])}] | {f(m["recall"])} [{f(rc[0])}, {f(rc[1])}] | {f(m["f1"])} [{f(fc[0])}, {f(fc[1])}] | {f(m["cost_per_1000_source_records"])} [{f(cc[0])}, {f(cc[1])}] |')
    details += ['']
    for ds,x in d['datasets'].items():
        details += [f'## {ds.replace("_"," ").title()} (seed {x["seed"]})','',
          f'{x["candidate_groups"]:,} candidates, {x["positive_groups"]:,} positives, {x["source_records"]:,} source records. Exact/rule/LR/LightGBM/chosen A2 all score the same candidate set. Rule grid: {d["rule_grid_definition"]}. Rule parameters selected on validation by minimizing FP×10 + missed-positive NO_MATCH×3 + REVIEW×1.','',
          '| System | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) | Manual workload |','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for s in SYSTEMS:
            m=x['systems'][s]['overall']; p=x['systems'][s]['policy']; work=p['manual_workload']
            details.append(f'| {NAMES[s]} | {f(m["precision"])} {ci(m,"precision")} | {f(m["recall"])} {ci(m,"recall")} | {f(m["f1"])} {ci(m,"f1")} | {f(m["auto_match_rate"])} {ci(m,"auto_match_rate")} | {m["false_positives_auto"]}/{m["auto_match_count"]} | {f(m["auto_match_precision"])} {ci(m,"auto_match_precision")} | {f(m["auto_match_fdr_upper_95_one_sided_clopper_pearson"])} | {f(m["review_rate"])} {ci(m,"review_rate")} | {f(m["cost_per_1000_source_records"])} {ci(m)} | {work["manual_records"]}/{work["source_records"]} ({f(work["rate"])}) |')
        details += ['', '### Per relationship type','', '| System | Type | n / positives | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) |','|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for s in SYSTEMS:
            for t in TYPES:
                m=x['systems'][s]['by_relationship_type'][t]
                details.append(f'| {NAMES[s]} | {TYPE_NAMES[t]} | {m["n_candidates"]:,} / {m["positives"]:,} | {f(m["precision"])} {ci(m,"precision")} | {f(m["recall"])} {ci(m,"recall")} | {f(m["f1"])} {ci(m,"f1")} | {f(m["auto_match_rate"])} {ci(m,"auto_match_rate")} | {m["false_positives_auto"]}/{m["auto_match_count"]} | {f(m["auto_match_precision"])} {ci(m,"auto_match_precision")} | {f(m["auto_match_fdr_upper_95_one_sided_clopper_pearson"])} | {f(m["review_rate"])} {ci(m,"review_rate")} | {f(m["cost_per_1000_source_records"])} {ci(m)} |')
        winners=[]
        for s in SYSTEMS:
            if s=='chosen_a2': continue
            for cohort,label in [('overall','overall'),*((t,TYPE_NAMES[t]) for t in TYPES)]:
                if cohort=='overall': a2=x['systems']['chosen_a2']['overall']; base=x['systems'][s]['overall']
                else: a2=x['systems']['chosen_a2']['by_relationship_type'][cohort]; base=x['systems'][s]['by_relationship_type'][cohort]
                if base['f1']>a2['f1']: winners.append(f'{NAMES[s]} has higher point-estimate F1 on {label} ({f(base["f1"])} vs {f(a2["f1"])}).')
                if base['cost_per_1000_source_records']<a2['cost_per_1000_source_records']: winners.append(f'{NAMES[s]} has lower point-estimate cost on {label} ({f(base["cost_per_1000_source_records"])} vs {f(a2["cost_per_1000_source_records"])} per 1,000 records).')
        details += ['', 'Point-estimate exceptions: ' + (' '.join(winners) if winners else 'No baseline exceeds chosen A2 F1 or cost on the reported cohorts.')]
        details += ['', '### Paired comparisons against chosen A2','', '| Baseline | A2 minus baseline F1 (wider 95% CI) | A2 minus baseline cost / 1,000 (wider 95% CI) | F1 includes zero | Cost includes zero |','|---|---:|---:|---|---|']
        for s,v in x['paired_differences_a2_minus_baseline'].items():
            details.append(f'| {NAMES[s]} | {f(v["f1_difference_a2_minus_baseline_headline_wider_ci95"][0])} to {f(v["f1_difference_a2_minus_baseline_headline_wider_ci95"][1])} | {f(v["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"][0])} to {f(v["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"][1])} | {v["f1_difference_a2_minus_baseline_includes_zero"]} | {v["cost_difference_per_1000_a2_minus_baseline_includes_zero"]} |')
        details += ['', '### Manual-workload reduction versus baselines','', '| Baseline | Baseline workload | A2 workload | Relative reduction | Paired absolute reduction (wider 95% CI) | Includes zero |','|---|---:|---:|---:|---:|---|']
        for s,v in x['manual_workload_comparison'].items():
            ciw=v['absolute_reduction_ci95']['headline_wider']
            details.append(f'| {NAMES[s]} | {f(v["baseline_manual_workload_rate"])} | {f(v["chosen_a2_manual_workload_rate"])} | {f(v["relative_reduction_vs_baseline"] or 0)} | {f(ciw[0])} to {f(ciw[1])} | {v["not_significant_if_absolute_ci_includes_zero"]} |')
        details += ['', 'Chosen A2 auto-match false-positive groups:', '']
        for t in TYPES:
            rows=x['chosen_a2_fp_rows_by_type'][t]
            details.append(f'- {TYPE_NAMES[t]}: {len(rows)}' + (''.join(f'; p={r["probability"]:.6f}, group size {r["group_size"]}' for r in rows) if rows else ''))
        details += ['', '### Workload and sensitivity','',
          f'Workload means unique source records in REVIEW or in a missed positive candidate routed NO_MATCH, after removing records already in any HIGH group; it is divided by all source records. This assumes a person must discover each missed positive and uses HIGH > REVIEW > NO_MATCH precedence.', '',
          d['methodology']['rule_design_tradeoffs'], '',
          'In the paired comparison table, an interval containing zero is not statistically distinguishable from zero at the reported bootstrap level. The rule baseline has a finite validation-tuned grid and uses amount/date signals already represented in the candidate generator; the review rule can raise its workload while reducing false positives.', '',
          'Test threshold sensitivity is descriptive only; the policy was fixed on validation. See the JSON for full cost sweeps and bootstrap draws.','']
    (ROOT/'docs/BASELINES.md').write_text('\n'.join(details),encoding='utf-8')
    # README short table, generated entirely from the JSON.
    rows=['<!-- BEGIN GENERATED PHASE B BASELINES -->','',
      '### Baseline comparison (clean test batches)','',
      'Cost intervals are the wider 95% bootstrap intervals; full metrics, paired comparisons and assumptions are in [docs/BASELINES.md](docs/BASELINES.md).','',
      '| Dataset | System | Precision | Recall | F1 | Cost / 1,000 source records (95% CI) |','|---|---|---:|---:|---:|---:|']
    for ds,x in d['datasets'].items():
        for s in SYSTEMS:
            m=x['systems'][s]['overall']; rows.append(f'| {ds.replace("_"," ")} | {NAMES[s]} | {f(m["precision"])} | {f(m["recall"])} | {f(m["f1"])} | {f(m["cost_per_1000_source_records"])} {ci(m)} |')
    rows += ['', '<!-- END GENERATED PHASE B BASELINES -->']
    readme=ROOT/'README.md'; cur=readme.read_text(encoding='utf-8'); a='<!-- BEGIN GENERATED PHASE B BASELINES -->'; b='<!-- END GENERATED PHASE B BASELINES -->'
    block='\n'.join(rows)
    if a in cur and b in cur: cur=cur[:cur.index(a)]+block+cur[cur.index(b)+len(b):]
    else: cur=cur.rstrip()+'\n\n'+block+'\n'
    readme.write_text(cur,encoding='utf-8')
    # Three compact, generated views: cost, manual workload, and sensitivity.
    colors=plt.cm.tab10(np.linspace(0,1,len(SYSTEMS)))
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for ax,(ds,x) in zip(axes,d['datasets'].items()):
        vals=[x['systems'][s]['overall']['cost_per_1000_source_records'] for s in SYSTEMS]
        lows=[v-x['systems'][s]['overall']['ci95']['cost_per_1000_source_records']['headline_wider'][0] for s,v in zip(SYSTEMS,vals)]
        highs=[x['systems'][s]['overall']['ci95']['cost_per_1000_source_records']['headline_wider'][1]-v for s,v in zip(SYSTEMS,vals)]
        ax.bar([NAMES[s] for s in SYSTEMS],vals,yerr=np.array([lows,highs]),capsize=4,color=colors); ax.set_ylabel('Cost per 1,000 source records'); ax.set_title(ds.replace('_',' ').title()); ax.tick_params(axis='x',rotation=22)
    fig.suptitle('Baseline cost with wider 95% bootstrap intervals'); fig.tight_layout(); fig.savefig(assets/'baselines_cost.png',dpi=160); plt.close(fig)
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for ax,(ds,x) in zip(axes,d['datasets'].items()):
        vals=[x['systems'][s]['policy']['manual_workload']['rate'] for s in SYSTEMS]; ax.bar([NAMES[s] for s in SYSTEMS],vals,color=colors); ax.set_ylabel('Manual-workload records / all source records'); ax.set_title(ds.replace('_',' ').title()); ax.tick_params(axis='x',rotation=22)
    fig.suptitle('Estimated manual workload'); fig.tight_layout(); fig.savefig(assets/'baselines_workload.png',dpi=160); plt.close(fig)
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for ax,(ds,x) in zip(axes,d['datasets'].items()):
        sens=x['threshold_sensitivity']['costs']
        for name in ('high','low'):
            z=[q for q in sens if q['sweep']==name]; ax.plot([q['threshold'] for q in z],[q['cost_per_1000_source_records'] for q in z],label=f'{name.title()} sweep')
        ax.set_xlabel('Threshold'); ax.set_ylabel('Descriptive test cost per 1,000 records'); ax.set_title(ds.replace('_',' ').title()); ax.legend()
    fig.suptitle('Frozen A2 threshold sensitivity (descriptive test results)'); fig.tight_layout(); fig.savefig(assets/'baselines_threshold_sensitivity.png',dpi=160); plt.close(fig)
    print('Generated docs/BASELINES.md, README Phase B block, and charts from baselines.json')

if __name__=='__main__':
    raise SystemExit("Legacy documentation renderer retired. See BENCHMARKS.md and reports/benchmarks/baselines.json.")
