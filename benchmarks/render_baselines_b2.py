"""Render Phase B2 comparison tables, README block and charts from JSON only."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT=Path(__file__).resolve().parents[1]; REPORT=ROOT/'reports/benchmarks/baselines.json'
SYSTEMS=('exact_reference_join','rule_v1_first_weaker','rule_v2_exact_then_fuzzy','logistic_regression',
         'lightgbm_uncalibrated_0_5','chosen_a2','frozen_v1')
TYPES=('one_to_one','one_to_many','many_to_one')
NAMES={'exact_reference_join':'Exact reference join','rule_v1_first_weaker':'Rule v1 (first weaker design)',
 'rule_v2_exact_then_fuzzy':'Rule v2 (exact then fuzzy 1:1)','logistic_regression':'Logistic regression',
 'lightgbm_uncalibrated_0_5':'LightGBM at 0.50','chosen_a2':'Chosen A2','frozen_v1':'Frozen v1'}
TN={'one_to_one':'1:1','one_to_many':'1:N','many_to_one':'N:1'}
def f(v): return f'{v:.4f}'
def ci(m,key):
    q=m['ci95'][key]['headline_wider']; return f'[{f(q[0])}, {f(q[1])}]'

def main():
    d=json.loads(REPORT.read_text(encoding='utf-8')); boot=d['methodology']['bootstrap_resamples']; costs=d['methodology']['costs']
    raw_high=d['datasets']['realistic']['systems']['lightgbm_uncalibrated_0_5']['config']['high']
    anchor,date_block=d['methodology']['bootstrap_units']
    prior_seeds=d['phase_b1_workload_correction']['earlier_test_seeds']
    details=['# Baselines and business impact (Phase B2)','',
      f'Every Phase B2 metric below comes from the new B2 clean test batches listed by seed. The first Phase B batches (seeds {prior_seeds["realistic"]} and {prior_seeds["structural_enriched"]}) informed the rule redesign; their prior results remain in `reports/benchmarks/baselines_phase_b1.json`. Rules use validation only; LR uses train/calibration only. Chosen A2/v1 artifacts and policies are frozen.',
      f'Bootstrap intervals use {boot:,} {anchor} resamples and {boot:,} {date_block} resamples, with the wider interval as headline.','',
      f'**F1 is secondary to cost:** F1 counts review-routed true matches as misses. Therefore raw LightGBM at {raw_high:.2f} can have higher F1 while costing more because its false-positive and review/no-match cost differs. Cost uses FP={costs["FP"]}, FN routed NO_MATCH={costs["FN_no_match"]}, REVIEW={costs["review"]}.','']
    correction=d['phase_b1_workload_correction']; old_ci=correction['original_reported_realistic_rule_v1_ci_pp']
    details += ['## Workload CI correction on the first Phase B batches','',
      f'The original realistic rule-v1 workload reduction was {f(correction["original_reported_realistic_rule_v1_reduction_pp"])} percentage points, but its reported interval was [{f(old_ci[0])}, {f(old_ci[1])}] points, which excluded the point estimate. The original JSON is retained as superseded evidence in `reports/benchmarks/baselines_phase_b1_initial.json`.','',
      correction['diagnosis'],'',
      'The table below is the corrected reanalysis of those same first batches; rates and paired differences use the same sampled source-record population and shared anchor-ID/date-block draws.','']
    old_names={'exact_reference_join':'Exact reference join','rule_based':'Rule v1 (first weaker design)',
      'logistic_regression':'Logistic regression','lightgbm_uncalibrated_0_5':'LightGBM at 0.50','chosen_a2':'Chosen A2'}
    for ds,x in correction['corrected_metrics'].items():
        details += [f'### {ds.replace("_"," ").title()} first-batch workload','',
          '| System | Workload rate (wider 95% CI) | Paired A2 minus baseline rate (wider 95% CI) |','|---|---:|---:|']
        for s,name in old_names.items():
            u=x['system_rate_ci95'][s]; q=u['headline_wider']
            if s=='chosen_a2': diff='—'
            else:
                z=x['a2_minus_baseline_difference_ci95'][s]
                a=z['anchor_transaction']['interval']; b=z['14_day_block']['interval']; w=[min(a[0],b[0]),max(a[1],b[1])]
                diff=f'{f(w[0])} to {f(w[1])}'
            details.append(f'| {name} | {f(u["anchor_transaction"]["point_estimate"])} [{f(q[0])}, {f(q[1])}] | {diff} |')
        details += ['', '| Baseline | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (%, wider 95% CI) |','|---|---:|---:|']
        for s,v in x['absolute_reductions'].items():
            if s not in ('rule_based','exact_reference_join'): continue
            q=v['absolute_reduction_ci95']['headline_wider']
            rq=v['relative_reduction_ci95']['headline_wider']
            details.append(f'| {old_names[s]} | {f(v["absolute_reduction_pp"])} [{f(100*q[0])}, {f(100*q[1])}] | {f(v["relative_reduction_percent"])} [{f(100*rq[0])}, {f(100*rq[1])}] |')
        details += ['']
    for ds,x in d['datasets'].items():
        details += [f'## {ds.replace("_"," ").title()} clean test (seed {x["seed"]})','',
          f'{x["transactions"]:,} transactions, {x["records_per_day"]} records/day, requested structural share {f(x["requested_structural_share"])}, realized share {f(x["actual_structural_share"])}, n-gram backend. Blocking yielded {x["candidate_groups"]:,} candidate groups ({x["positives"]:,} positive, {x["negatives"]:,} negative) over {x["source_records"]:,} source records. This is the B2 batch; it was generated after the first Phase B batches informed rule redesign.','',
          '### Cost first','',
          '| System | Cost / 1,000 source records (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) |','|---|---:|---:|---:|---:|---:|']
        for s in SYSTEMS:
            m=x['systems'][s]['overall']; p=x['systems'][s]['policy']
            details.append(f'| {NAMES[s]} | {f(m["cost_per_1000_source_records"])} {ci(m,"cost_per_1000_source_records")} | {m["false_positives_auto"]}/{m["auto_match_count"]} | {f(m["auto_match_precision"])} {ci(m,"auto_match_precision")} | {f(m["auto_match_fdr_upper_95_one_sided_clopper_pearson"])} | {f(m["review_rate"])} {ci(m,"review_rate")} |')
        details += ['', '### F1 secondary','', '| System | n candidates | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) |','|---|---:|---:|---:|---:|']
        for s in SYSTEMS:
            m=x['systems'][s]['overall']; details.append(f'| {NAMES[s]} | {m["n_candidates"]:,} | {f(m["precision"])} {ci(m,"precision")} | {f(m["recall"])} {ci(m,"recall")} | {f(m["f1"])} {ci(m,"f1")} |')
        details += ['', '### Per relationship type','', '| System | Type | n / positives | Cost / 1,000 (wider 95% CI) | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact FDR upper bound | Review rate (wider 95% CI) |','|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for s in SYSTEMS:
            for t in TYPES:
                m=x['systems'][s]['by_relationship_type'][t]
                details.append(f'| {NAMES[s]} | {TN[t]} | {m["n_candidates"]:,}/{m["positives"]:,} | {f(m["cost_per_1000_source_records"])} {ci(m,"cost_per_1000_source_records")} | {f(m["precision"])} {ci(m,"precision")} | {f(m["recall"])} {ci(m,"recall")} | {f(m["f1"])} {ci(m,"f1")} | {m["false_positives_auto"]}/{m["auto_match_count"]} | {f(m["auto_match_precision"])} {ci(m,"auto_match_precision")} | {f(m["auto_match_fdr_upper_95_one_sided_clopper_pearson"])} | {f(m["review_rate"])} {ci(m,"review_rate")} |')
        details += ['', '### Paired differences versus chosen A2','', 'A2 minus baseline; CIs use the same anchor-ID and date-block resamples. An interval containing zero is not statistically distinguishable from zero.','', '| Baseline | F1 difference (wider 95% CI) | Cost difference / 1,000 (wider 95% CI) | F1 CI includes 0 | Cost CI includes 0 |','|---|---:|---:|---|---|']
        for s,v in x['paired_differences_a2_minus_baseline'].items():
            details.append(f'| {NAMES[s]} | {f(v["f1_difference_a2_minus_baseline_headline_wider_ci95"][0])} to {f(v["f1_difference_a2_minus_baseline_headline_wider_ci95"][1])} | {f(v["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"][0])} to {f(v["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"][1])} | {v["f1_difference_a2_minus_baseline_includes_zero"]} | {v["cost_difference_per_1000_a2_minus_baseline_includes_zero"]} |')
        details += ['', '### Manual workload','',
          'Workload is the unique source records appearing in a REVIEW candidate or a positive candidate routed NO_MATCH, excluding any record in a HIGH group, divided by the source-record population. This assumes humans must discover missed positives. Both systems in each paired draw use the same sampled clusters and the denominator is source records in that draw. Workload CI method is stored per metric: percentile if it includes the point estimate, otherwise centered absolute bootstrap error. Code asserts every CI contains its point estimate.','',
          '| Baseline | Baseline rate (95% CI) | A2 rate (95% CI) | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (percent, wider 95% CI) |','|---|---:|---:|---:|---:|']
        for s,v in x['manual_workload_comparison_vs_a2'].items():
            ba=v['absolute_reduction_ci95']['headline_wider']; ra=v['relative_reduction_ci95']['anchor_transaction']['interval']; rb=v['relative_reduction_ci95']['14_day_block']['interval']; rw=[min(ra[0],rb[0]),max(ra[1],rb[1])]
            rate_ci=x['systems'][s]['policy']['manual_workload']['ci95']['headline_wider']
            a2_ci=x['systems']['chosen_a2']['policy']['manual_workload']['ci95']['headline_wider']
            details.append(f'| {NAMES[s]} | {f(v["baseline_workload_rate"])} [{f(rate_ci[0])}, {f(rate_ci[1])}] | {f(v["chosen_a2_workload_rate"])} [{f(a2_ci[0])}, {f(a2_ci[1])}] | {f(v["absolute_reduction_pp"])} [{f(100*ba[0])}, {f(100*ba[1])}] | {f(v["relative_reduction_percent"] or 0)} [{f(100*rw[0])}, {f(100*rw[1])}] |')
        exceptions=[]
        for s in SYSTEMS:
            if s=='chosen_a2': continue
            for cohort,label in [('overall','overall'),*((t,TN[t]) for t in TYPES)]:
                m=x['systems'][s]['overall'] if cohort=='overall' else x['systems'][s]['by_relationship_type'][cohort]
                a=x['systems']['chosen_a2']['overall'] if cohort=='overall' else x['systems']['chosen_a2']['by_relationship_type'][cohort]
                comparisons=[('cost_per_1000_source_records','lower cost',False),('f1','higher F1',True),
                  ('precision','higher precision',True),('recall','higher recall',True),
                  ('auto_match_rate','higher auto-match rate',True),('review_rate','lower review rate',False),
                  ('auto_match_fdr_upper_95_one_sided_clopper_pearson','lower exact FDR upper bound',False),
                  ('false_positives_auto','fewer auto-match false positives',False)]
                for key,title,higher_is_better in comparisons:
                    if (higher_is_better and m[key]>a[key]) or (not higher_is_better and m[key]<a[key]):
                        exceptions.append(f'{NAMES[s]} has {title} on {label}: {f(m[key])} vs A2 {f(a[key])}.')
            if x['systems'][s]['policy']['manual_workload']['rate'] < x['systems']['chosen_a2']['policy']['manual_workload']['rate']:
                exceptions.append(f'{NAMES[s]} has lower manual-workload rate overall: {f(x["systems"][s]["policy"]["manual_workload"]["rate"])} vs A2 {f(x["systems"]["chosen_a2"]["policy"]["manual_workload"]["rate"])}.')
        details += ['', '### Where another baseline beats A2','', ' '.join(exceptions) if exceptions else 'No baseline has a better point estimate on the reported metrics.','',
          '### Rule definitions','',
          'Rule v1 is the first weaker pre-redesign version and remains reported as a separate baseline. Rule v2 first autos exact, nonmissing reference-equal blocked candidates. It then applies validation-tuned amount/date/vendor checks to remaining 1:1 candidates only; all three pass routes AUTO and exactly two REVIEW. It can auto exact structural candidates, but cannot fuzzy-match 1:N/N:1, does not search subset sums, and does not produce candidates outside the blocking universe. No v3 structural upper-bound rule was built.','',
          f'On validation, rule v2 cost was {x["v2_validation_comparison"]["v2_cost_units"]:,} cost units versus exact join {x["v2_validation_comparison"]["exact_join_cost_units"]:,}; non-worseness check: {x["v2_validation_comparison"]["v2_not_worse_than_exact"]}. Full validation grid is saved in the JSON.','']
    doc=ROOT/'docs/BASELINES.md'; doc.write_text('\n'.join(details),encoding='utf-8')
    readme_rows=['<!-- BEGIN GENERATED PHASE B BASELINES -->','', '### Baseline comparison: cost first','',
      'Costs are per 1,000 source records with wider 95% bootstrap CIs. F1 is secondary: it counts review-routed matches as misses, so raw LightGBM at 0.50 can score higher F1 while costing more. Full results, per-type metrics, paired comparisons and workload assumptions are in [docs/BASELINES.md](docs/BASELINES.md).','',
      '| Dataset | System | Cost / 1,000 records (wider 95% CI) | F1 (wider 95% CI) |','|---|---|---:|---:|']
    for ds,x in d['datasets'].items():
        for s in SYSTEMS:
            m=x['systems'][s]['overall']; readme_rows.append(f'| {ds.replace("_"," ")} (seed {x["seed"]}) | {NAMES[s]} | {f(m["cost_per_1000_source_records"])} {ci(m,"cost_per_1000_source_records")} | {f(m["f1"])} {ci(m,"f1")} |')
    readme_rows+=['','<!-- END GENERATED PHASE B BASELINES -->']; readme=ROOT/'README.md'; cur=readme.read_text(encoding='utf-8'); start='<!-- BEGIN GENERATED PHASE B BASELINES -->'; end='<!-- END GENERATED PHASE B BASELINES -->'; block='\n'.join(readme_rows)
    if start in cur and end in cur: cur=cur[:cur.index(start)]+block+cur[cur.index(end)+len(end):]
    else: cur=cur.rstrip()+'\n\n'+block+'\n'
    readme.write_text(cur,encoding='utf-8')
    assets=ROOT/'docs/assets'; assets.mkdir(parents=True,exist_ok=True); colors=plt.cm.tab10(np.linspace(0,1,len(SYSTEMS)))
    fig,axes=plt.subplots(1,len(d['datasets']),figsize=(15,5))
    for ax,(ds,x) in zip(axes,d['datasets'].items()):
        vals=[x['systems'][s]['overall']['cost_per_1000_source_records'] for s in SYSTEMS]
        lows=[v-x['systems'][s]['overall']['ci95']['cost_per_1000_source_records']['headline_wider'][0] for s,v in zip(SYSTEMS,vals)]
        highs=[x['systems'][s]['overall']['ci95']['cost_per_1000_source_records']['headline_wider'][1]-v for s,v in zip(SYSTEMS,vals)]
        ax.bar(range(len(SYSTEMS)),vals,yerr=np.array([lows,highs]),capsize=3,color=colors); ax.set_xticks(range(len(SYSTEMS)),[NAMES[s] for s in SYSTEMS],rotation=55,ha='right'); ax.set_ylabel('Cost / 1,000 source records'); ax.set_title(ds.replace('_',' ').title())
    fig.suptitle('Phase B2 baseline cost (wider 95% CI)'); fig.tight_layout(); fig.savefig(assets/'baselines_b2_cost.png',dpi=160); plt.close(fig)
    fig,axes=plt.subplots(1,len(d['datasets']),figsize=(15,5))
    for ax,(ds,x) in zip(axes,d['datasets'].items()):
        vals=[x['systems'][s]['policy']['manual_workload']['rate'] for s in SYSTEMS]; ax.bar(range(len(SYSTEMS)),vals,color=colors); ax.set_xticks(range(len(SYSTEMS)),[NAMES[s] for s in SYSTEMS],rotation=55,ha='right'); ax.set_ylabel('Manual-workload rate'); ax.set_title(ds.replace('_',' ').title())
    fig.suptitle('Phase B2 manual workload'); fig.tight_layout(); fig.savefig(assets/'baselines_b2_workload.png',dpi=160); plt.close(fig)
    print('Rendered B2 README, docs and charts from reports/benchmarks/baselines.json')

if __name__=='__main__':
    raise SystemExit("Legacy documentation renderer retired. See BENCHMARKS.md and reports/benchmarks/baselines.json.")
