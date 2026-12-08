"""Add wider workload CI envelopes from saved per-unit results; no test rescoring."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
path=ROOT/'reports/benchmarks/baselines.json'
data=json.loads(path.read_text(encoding='utf-8'))

def widen_workload_report(report):
    for dataset in report['datasets'].values():
        for system,units in dataset['manual_workload_bootstrap']['system_rate_ci95'].items():
            a=units['anchor_transaction']['interval']; b=units['14_day_block']['interval']
            point=units['anchor_transaction']['point_estimate']
            assert a[0]<=point<=a[1] and b[0]<=point<=b[1]
            units['headline_wider']=[min(a[0],b[0]),max(a[1],b[1])]
            if system in dataset.get('systems',{}):
                dataset['systems'][system]['policy']['manual_workload']['ci95']['headline_wider']=units['headline_wider']
        for by_system in dataset['manual_workload_bootstrap']['a2_minus_baseline_difference_ci95'].values():
            for summary in by_system.values():
                assert summary['interval'][0]<=summary['point_estimate']<=summary['interval'][1]

for dataset in data['datasets'].values():
    label='realistic' if dataset['seed']==20261211 else 'enriched'
    batch=ROOT/'data/benchmarks'/f'a2_fresh_{label}_seed{dataset["seed"]}'/'ngram'
    generation=json.loads((batch/'_generation_summary.json').read_text(encoding='utf-8'))
    feature_manifest=json.loads((batch/'features.manifest.json').read_text(encoding='utf-8'))
    dataset['generation_summary']=generation
    dataset['actual_structural_share']=sum(v for k,v in generation['structural_type_counts'].items() if k!='one_to_one')/generation['n_ground_truth_txns']
    dataset['feature_cache_sha256']=feature_manifest.get('parquet_sha256',feature_manifest.get('content_sha256'))
    widen_workload_report({'datasets':{'one':dataset}})
    for comparison in dataset['manual_workload_comparison_vs_a2'].values():
        for key in ('relative_reduction_ci95','a2_minus_baseline_difference_ci95'):
            units=comparison[key]
            a=units['anchor_transaction']['interval']; b=units['14_day_block']['interval']
            units['headline_wider']=[min(a[0],b[0]),max(a[1],b[1])]
            point=units['anchor_transaction']['point_estimate']
            assert a[0]<=point<=a[1] and b[0]<=point<=b[1]

# Preserve the corrected first-batch workload calculations as an explicit audit table.
prior_path=ROOT/'reports/benchmarks/baselines_phase_b1.json'
prior=json.loads(prior_path.read_text(encoding='utf-8'))
widen_workload_report(prior)
for dataset in prior['datasets'].values():
    for comparison in dataset['manual_workload_comparison'].values():
        for key in ('relative_reduction_ci95','a2_minus_baseline_difference_ci95'):
            if key in comparison:
                units=comparison[key]
                a=units['anchor_transaction']['interval']; b=units['14_day_block']['interval']
                units['headline_wider']=[min(a[0],b[0]),max(a[1],b[1])]
                assert a[0]<=units['anchor_transaction']['point_estimate']<=a[1]
                assert b[0]<=units['14_day_block']['point_estimate']<=b[1]
prior_path.write_text(json.dumps(prior,indent=2)+'\n',encoding='utf-8')
initial=json.loads((ROOT/'reports/benchmarks/baselines_phase_b1_initial.json').read_text(encoding='utf-8'))
old_rule=initial['datasets']['realistic']['manual_workload_comparison']['rule_based']
data['phase_b1_workload_correction']={
  'earlier_test_seeds':prior.get('test_seeds',{}),
  'corrected_first_batch_report':'reports/benchmarks/baselines_phase_b1.json',
  'initial_flawed_report':'reports/benchmarks/baselines_phase_b1_initial.json',
  'original_reported_realistic_rule_v1_reduction_pp':old_rule['absolute_reduction']*100,
  'original_reported_realistic_rule_v1_ci_pp':[100*x for x in old_rule['absolute_reduction_ci95']['headline_wider']],
  'corrected_metrics':{ds:{'system_rate_ci95':x['manual_workload_bootstrap']['system_rate_ci95'],
    'a2_minus_baseline_difference_ci95':x['manual_workload_bootstrap']['a2_minus_baseline_difference_ci95'],
    'absolute_reductions':x['manual_workload_comparison']} for ds,x in prior['datasets'].items()},
  'diagnosis':'The point workload rates used the complete source-record population, but bootstrap draws included candidates only when their anchor unit appeared and divided those partial unions by the full-batch denominator. This mismatched sampled numerator and denominator and biased nonlinear unique-record workload draws downward. The correction samples source-record units with the same anchor/date multiplicities as candidate decisions, divides by source records in that same draw, and uses shared paired draws across systems.'}
data['methodology']['workload_ci_diagnosis']=data['phase_b1_workload_correction']['diagnosis']
path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
print('Finalized saved workload CI envelopes; test batches were not rescored.')
