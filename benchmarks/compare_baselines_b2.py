"""Evaluate redesigned rule baselines on the B2 clean fresh test batches.

All rule selection is validation-only. Frozen v1/A2 artifacts and policies are
read-only. The test batches are scored once and protected by a run sentinel.
"""
from __future__ import annotations
import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks')); sys.path.insert(0,str(ROOT))
import compare_baselines as old
from workload_ci import bootstrap_workloads

CASES=(('realistic',20261211,'realistic',.14,900000),
       ('structural_enriched',20261212,'enriched',.26,1100000))
SYSTEMS=('exact_reference_join','rule_v1_first_weaker','rule_v2_exact_then_fuzzy',
         'logistic_regression','lightgbm_uncalibrated_0_5','chosen_a2','frozen_v1')
NAMES={'exact_reference_join':'Exact reference join',
       'rule_v1_first_weaker':'Rule v1 (first, weaker design)',
       'rule_v2_exact_then_fuzzy':'Rule v2 (exact then fuzzy 1:1)',
       'logistic_regression':'Logistic regression',
       'lightgbm_uncalibrated_0_5':'LightGBM at 0.50',
       'chosen_a2':'Chosen A2','frozen_v1':'Frozen v1'}

def exact_matches(frame,ledger,settlement):
    lrefs=ledger.set_index('ledger_id').reference_id.to_dict()
    srefs=settlement.set_index('settlement_id').reference_id.to_dict()
    high=np.zeros(len(frame),dtype=bool)
    for i,row in enumerate(frame.itertuples()):
        refs=[lrefs.get(x) for x in str(row.ledger_public_id).split('|')]
        refs += [srefs.get(x) for x in str(row.settlement_public_id).split('|')]
        if refs and all(not old.is_missing_reference(v) for v in refs):
            norm=[old.normalize_reference(v) for v in refs]
            high[i]=bool(norm[0] and all(v==norm[0] for v in norm))
    return high

def v2_decisions(frame,vendor,params,exact):
    high=exact.copy(); review=np.zeros(len(frame),dtype=bool)
    if params is None: return high,review
    fuzzy_eligible=(frame.relationship_type.astype(str).to_numpy()=='one_to_one') & ~exact
    fuzzy_frame=frame.loc[fuzzy_eligible].reset_index(drop=True)
    fuzzy_score=np.asarray(vendor)[fuzzy_eligible]
    if len(fuzzy_frame):
        fh,fr,_=old.rule_decisions(fuzzy_frame,fuzzy_score,params)
        high[fuzzy_eligible]=fh; review[fuzzy_eligible]=fr
    return high,review

def tune_v2(val,vendor,ledger,settlement):
    exact=exact_matches(val,ledger,settlement)
    y=val.label.to_numpy(np.int8); records=int(val.attrs['source_records'])
    rows=[]
    # Exact-only is an explicit v2 option; it guarantees the validation check
    # compares against an available no-fuzzy configuration without test tuning.
    high=exact.copy(); review=np.zeros(len(val),dtype=bool)
    metric=old.all_policy_metrics(y,high,review,records)
    rows.append({'parameters':None,'fuzzy_enabled':False,'exact_high':int(exact.sum()),
      'cost_units':metric['cost_units'],'cost_per_1000_source_records':metric['cost_per_1000_source_records'],
      'auto_matches':metric['auto_match_count'],'reviews':metric['review_candidate_count'],
      'fp':metric['false_positives_auto'],'fn_no_match':metric['false_negatives_no_match']})
    for tol in old.RULE_GRID['relative_amount_tolerance']:
      for date in old.RULE_GRID['date_window_days']:
       for vmin in old.RULE_GRID['rapidfuzz_token_set_ratio_min']:
        params={'relative_amount_tolerance':tol,'date_window_days':date,'rapidfuzz_token_set_ratio_min':vmin}
        hi,rv=v2_decisions(val,vendor,params,exact)
        metric=old.all_policy_metrics(y,hi,rv,records)
        rows.append({'parameters':params,'fuzzy_enabled':True,'exact_high':int(exact.sum()),
          'cost_units':metric['cost_units'],'cost_per_1000_source_records':metric['cost_per_1000_source_records'],
          'auto_matches':metric['auto_match_count'],'reviews':metric['review_candidate_count'],
          'fp':metric['false_positives_auto'],'fn_no_match':metric['false_negatives_no_match']})
    best=min(rows,key=lambda r:(r['cost_units'],r['fuzzy_enabled'],r['reviews'],
      (r['parameters'] or {}).get('relative_amount_tolerance',0),
      (r['parameters'] or {}).get('date_window_days',0),
      -(r['parameters'] or {}).get('rapidfuzz_token_set_ratio_min',0)))
    exact_cost=rows[0]['cost_units']
    if best['cost_units']>exact_cost: raise AssertionError('v2 validation cost exceeded exact join despite exact-only option')
    return best['parameters'],rows,exact_cost,best['cost_units']

def source_clusters(batch,ledger,settlement,frame,dates):
    lt=pd.read_csv(batch/'_hidden_ledger_truth.csv').set_index('ledger_id')['_gt_txn_id'].astype(str).to_dict()
    st=pd.read_csv(batch/'_hidden_settlement_truth.csv').set_index('settlement_id')['_gt_txn_id'].astype(str).to_dict()
    source_ids=list(ledger.ledger_id.astype(str))+list(settlement.settlement_id.astype(str))
    members=[]
    for rid in source_ids:
        raw=lt.get(rid) if rid in lt else st.get(rid)
        value=[part for part in str(raw).split('|') if part and part!='nan']
        if not value: raise ValueError(f'missing ground-truth membership for {rid}')
        members.append(value)
    origin=min(list(pd.to_datetime(ledger.txn_date))+list(pd.to_datetime(settlement.txn_date)))
    record_blocks=[str((pd.Timestamp(d)-origin).days//14) for d in list(ledger.txn_date)+list(settlement.txn_date)]
    candidate_dates=old.candidate_dates(frame,old.source_date_map(ledger,settlement))
    candidate_blocks=[str((pd.Timestamp(d)-origin).days//14) for d in candidate_dates]
    return source_ids,members,record_blocks,candidate_blocks,candidate_dates

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--allow-repeat',action='store_true'); args=ap.parse_args()
    state=ROOT/'data/benchmarks/.state'; state.mkdir(parents=True,exist_ok=True)
    sentinel=state/'baselines_b2_fresh_seed20261211_20261212.json'
    if sentinel.exists() and not args.allow_repeat: raise SystemExit('Refusing second B2 test scoring pass; pass --allow-repeat.')
    override=sentinel.exists() and args.allow_repeat
    sentinel.write_text(json.dumps({'started_utc':datetime.now(timezone.utc).isoformat(),
      'allow_repeat_override':override})+'\n',encoding='utf-8')
    result={'schema_version':2,'test_seeds':{'realistic':20261211,'structural_enriched':20261212},
      'test_batch_statement':'All B2 metrics come from independently generated test batches at 5,000 transactions, 3 records/day, n-gram backend. Earlier Phase B batches (realistic seed 20261209, enriched seed 20261210) informed the v2 rule redesign and are retained in baselines_phase_b1.json. No test metric tuned a rule, model, or policy.',
      'earlier_batch_informed_rule_redesign':True,'test_evaluated_once':not override,
      'allow_repeat_override':bool(override),'successful_evaluation_passes':1,
      'earlier_report':'reports/benchmarks/baselines_phase_b1.json',
      'methodology':{'costs':{'FP':10,'FN_no_match':3,'review':1},'bootstrap_resamples':1000,
        'bootstrap_units':['source transaction ground-truth ID','contiguous 14-day date band'],
        'headline_ci':'wider of anchor-ID and 14-day-block 95% CIs; point estimates are asserted inside each workload CI',
        'f1_definition':'Candidate-group F1 treats both REVIEW and NO_MATCH positives as not auto-matched, so reviewed true matches count as misses.',
        'conflict_resolution':'Preserve every candidate decision; for per-record work apply HIGH > REVIEW > NO_MATCH. Conflicting HIGH groups remain visible.',
        'rule_v1':'First weaker amount/date/vendor baseline, designed before viewing the first Phase B test results; all three checks pass for AUTO, exactly two for REVIEW.',
        'rule_v2':'Within the same blocked candidate universe, exact nonmissing reference equality is AUTO first. For remaining 1:1 candidate rows only, fuzzy amount/date/vendor checks are validation tuned: all three pass AUTO, exactly two REVIEW. Exact structural candidate groups can match; fuzzy 1:N/N:1 cannot. No subset-sum search is implemented because it would be a separate structural matcher and would need an independent recall/complexity evaluation.',
        'manual_workload':'Unique source records in REVIEW groups or positive candidates routed NO_MATCH, excluding records in any HIGH group; divide by source records in the same bootstrap population. Assumes humans must discover missed positives.',
        'workload_ci':'Paired resamples use shared sampled anchor IDs or 14-day bands for every system. The denominator is the unique source records belonging to sampled clusters. If the ordinary percentile interval excludes the finite-batch point due the nonlinear set-union workload statistic, a centered absolute-bootstrap-error interval is reported and its method is recorded; every interval is asserted to contain the point estimate.'},
      'rule_grid':old.RULE_GRID,'datasets':{}}
    for ds,seed,label,share,id_offset in CASES:
        batch=ROOT/'data/benchmarks'/f'a2_fresh_{label}_seed{seed}'/'ngram'
        generation=json.loads((batch/'_generation_summary.json').read_text(encoding='utf-8'))
        feature_manifest=json.loads((batch/'features.manifest.json').read_text(encoding='utf-8'))
        test=pd.read_parquet(batch/'features.parquet'); test.columns=[str(c) for c in test.columns]
        ledger=pd.read_csv(batch/'ledger.csv'); settlement=pd.read_csv(batch/'settlement.csv')
        records=len(ledger)+len(settlement); y=test.label.to_numpy(np.int8); typ=test.relationship_type.astype(str).to_numpy()
        base_dir=old.split_paths(ds); tr=old.load_frame(base_dir/'train'); cal=old.load_frame(base_dir/'calibration'); val=old.load_frame(base_dir/'val')
        for f in (tr,cal,val): f.columns=[str(c) for c in f.columns]
        train_records=len(pd.read_csv(base_dir/'train/ledger.csv'))+len(pd.read_csv(base_dir/'train/settlement.csv'))
        valroot=base_dir/'val'; vledger=pd.read_csv(valroot/'ledger.csv'); vsettlement=pd.read_csv(valroot/'settlement.csv')
        val.attrs['source_records']=len(vledger)+len(vsettlement)
        for f in (tr,cal): f.attrs['source_records']=train_records
        feature_cols=joblib.load(ROOT/'models/reconguard_a2_realistic_seed42_ngram.joblib')['feature_cols']
        val_vendor=old.compute_rule_vendor_scores(val,vledger,vsettlement)
        v1_params,v1_grid=old.tune_rules(val,val_vendor)
        v2_params,v2_grid,exact_val_cost,v2_val_cost=tune_v2(val,val_vendor,vledger,vsettlement)
        val_exact=exact_matches(val,vledger,vsettlement)
        val_v2h,val_v2r=v2_decisions(val,val_vendor,v2_params,val_exact)
        val_exact_m=old.all_policy_metrics(val.label.to_numpy(np.int8),val_exact,np.zeros(len(val),bool),val.attrs['source_records'])
        val_v2_m=old.all_policy_metrics(val.label.to_numpy(np.int8),val_v2h,val_v2r,val.attrs['source_records'])
        if val_v2_m['cost_units']>val_exact_m['cost_units']: raise AssertionError('v2 was worse than exact join on validation')
        test.attrs['source_records']=records
        anchors,anchor_idx=np.unique(test.anchor_transaction_id.astype(str).to_numpy(),return_inverse=True)
        date_map=old.source_date_map(ledger,settlement); candidate_dt=old.candidate_dates(test,date_map)
        metric_blocks=((candidate_dt-candidate_dt.min()).days//14).to_numpy(); n_blocks=len(np.unique(metric_blocks))
        x=test[feature_cols].to_numpy(dtype=np.float64)
        a2=joblib.load(ROOT/'models/reconguard_a2_realistic_seed42_ngram.joblib')
        if a2.get('embedding_backend')!='fallback_ngram_hash' or a2.get('dataset')!='realistic': raise RuntimeError('frozen chosen A2 artifact identity mismatch')
        a2_prob=np.asarray(a2['calibrator'].predict_proba(x)[:,1],dtype=float)
        if not np.allclose(a2_prob,a2['model'].predict_proba(x)[:,1],rtol=0,atol=1e-12): raise RuntimeError('chosen A2 identity calibrator changed')
        a2_high=a2_prob>=.90; a2_review=(a2_prob>=1/3)&(a2_prob<.90)
        raw_prob=a2['model'].predict_proba(x)[:,1]; raw_high=raw_prob>=.5; raw_review=np.zeros(len(y),bool)
        scaler=StandardScaler().fit(tr[feature_cols].to_numpy(float))
        lr=LogisticRegression(C=1.,solver='lbfgs',random_state=42,max_iter=2000)
        lr.fit(scaler.transform(tr[feature_cols].to_numpy(float)),tr.label.to_numpy(np.int8))
        cr=lr.predict_proba(scaler.transform(cal[feature_cols].to_numpy(float)))[:,1]
        sigmoid=LogisticRegression(C=1e6,solver='lbfgs',random_state=42,max_iter=1000)
        sigmoid.fit(logit(np.clip(cr,1e-8,1-1e-8)).reshape(-1,1),cal.label.to_numpy(np.int8))
        lp=sigmoid.predict_proba(logit(np.clip(lr.predict_proba(scaler.transform(x))[:,1],1e-8,1-1e-8)).reshape(-1,1))[:,1]
        lr_high=lp>=.9; lr_review=(lp>=1/3)&(lp<.9)
        v1=joblib.load(ROOT/'models/reconlens_phase4_final.joblib')
        v1p=np.asarray(v1['calibrator'].predict_proba(test[v1['feature_cols']].to_numpy(float))[:,1],dtype=float)
        v1h=v1p>=.85; v1r=(v1p>=.5)&(v1p<.85)
        exact=exact_matches(test,ledger,settlement); no_review=np.zeros(len(test),bool)
        vendor=old.compute_rule_vendor_scores(test,ledger,settlement)
        r1h,r1r,_=old.rule_decisions(test,vendor,v1_params)
        r2h,r2r=v2_decisions(test,vendor,v2_params,exact)
        dec={
          'exact_reference_join':(np.zeros(len(y)),exact,no_review,{'method':'exact normalized, nonmissing references across each candidate group'}),
          'rule_v1_first_weaker':(np.full(len(y),np.nan),r1h,r1r,{'method':'first weaker candidate rule; validation-tuned',**v1_params}),
          'rule_v2_exact_then_fuzzy':(np.full(len(y),np.nan),r2h,r2r,{'method':'exact reference first, then fuzzy 1:1 only; no subset-sum', 'fuzzy_parameters':v2_params}),
          'logistic_regression':(lp,lr_high,lr_review,{'method':'22-feature standardized LR plus calibration-split sigmoid','high':.9,'low':1/3}),
          'lightgbm_uncalibrated_0_5':(raw_prob,raw_high,raw_review,{'method':'frozen A2 LightGBM raw probability','high':.5,'low':.5}),
          'chosen_a2':(a2_prob,a2_high,a2_review,{'method':'frozen selected A2 n-gram policy','high':.9,'low':1/3}),
          'frozen_v1':(v1p,v1h,v1r,{'method':'frozen v1 artifact and original thresholds','high':.85,'low':.5})}
        outputs={}; hi_map={}; rv_map={}; probs={}; point_rates={}
        for off,name in enumerate(SYSTEMS):
            prob,hi,rv,config=dec[name]; probs[name]=prob; hi_map[name]=hi; rv_map[name]=rv
            metric=old.with_intervals(y,hi,rv,typ,anchor_idx,metric_blocks,len(anchors),n_blocks,records,seed+off*37)
            full=old.all_policy_metrics(y,hi,rv,records); point_rates[name]=old.workload_rate(hi,rv,y,test,records)['rate']
            auto_fp=int(((y==0)&hi).sum())
            outputs[name]={'config':config,'overall':metric['overall'],
              'by_relationship_type':{t:metric[t] for t in old.TYPES},
              'policy':{**full,'auto_match_fdr_upper_95_one_sided_clopper_pearson':full['auto_match_fdr_upper_95_one_sided_clopper_pearson'],
                'outcomes':{'HIGH':int(hi.sum()),'REVIEW':int(rv.sum()),'NO_MATCH':int((~hi&~rv).sum())},
                'conflicts':old.conflict_summary(test,hi,len(ledger),len(settlement)),
                'manual_workload':old.workload_rate(hi,rv,y,test,records)}}
            if name=='chosen_a2':
                outputs[name]['false_positive_rows']=[{'relationship_type':str(typ[i]),'probability':float(prob[i]),
                  'group_size':int(test.iloc[i].group_size)} for i in np.flatnonzero((y==0)&hi)]
        # Paired F1/cost differences use the same anchor and 14-day bootstrap draws.
        paired={name:old.paired_bootstrap(y,a2_high,a2_review,hi_map[name],rv_map[name],anchor_idx,
          metric_blocks,len(anchors),n_blocks,records,seed+600+i*19) for i,name in enumerate(SYSTEMS) if name!='chosen_a2'}
        source_ids,record_gt,record_blocks,candidate_blocks,candidate_dates=source_clusters(batch,ledger,settlement,test,candidate_dt)
        workload=bootstrap_workloads(test,{s:(hi_map[s],rv_map[s]) for s in SYSTEMS},y,source_ids,record_gt,
          test.anchor_transaction_id.astype(str).tolist(),record_blocks,candidate_blocks,point_rates,
          resamples=1000,seed=seed+1000)
        for name in SYSTEMS:
            outputs[name]['policy']['manual_workload']['ci95']=workload['system_rate_ci95'][name]
        workload_comparison={}
        for name in SYSTEMS:
            if name=='chosen_a2': continue
            absolute=workload['baseline_minus_a2_absolute_reduction_ci95'][name]
            relative=workload['baseline_minus_a2_relative_reduction_ci95'][name]
            lo=absolute['anchor_transaction']['interval']; hi=absolute['14_day_block']['interval']
            wide=[min(lo[0],hi[0]),max(lo[1],hi[1])]
            workload_comparison[name]={'baseline_workload_rate':point_rates[name],'chosen_a2_workload_rate':point_rates['chosen_a2'],
              'absolute_reduction_pp':100*(point_rates[name]-point_rates['chosen_a2']),
              'absolute_reduction_ci95':{'anchor_transaction':lo,'14_day_block':hi,'headline_wider':wide},
              'relative_reduction_percent':100*(point_rates[name]-point_rates['chosen_a2'])/point_rates[name] if point_rates[name] else None,
              'relative_reduction_ci95':relative,
              'a2_minus_baseline_difference_ci95':workload['a2_minus_baseline_difference_ci95'][name],
              'point_contained_asserted':True}
        # Cost sensitivities are descriptive; no threshold selection is done here.
        result['datasets'][ds]={'seed':seed,'requested_structural_share':share,'id_offset':id_offset,
          'actual_structural_share':sum(v for k,v in generation['structural_type_counts'].items() if k!='one_to_one')/generation['n_ground_truth_txns'],
          'generation_summary':generation,'feature_cache_sha256':feature_manifest.get('parquet_sha256',feature_manifest.get('content_sha256')),
          'embedding_backend':'fallback_ngram_hash','transactions':5000,'records_per_day':3,
          'candidate_groups':len(test),'positives':int(y.sum()),'negatives':int(len(y)-y.sum()),
          'positive_rate':float(y.mean()),'source_records':records,
          'relationship_type_counts':{t:{'n':int((typ==t).sum()),'positives':int(((typ==t)&(y==1)).sum()),
            'negatives':int(((typ==t)&(y==0)).sum())} for t in old.TYPES},
          'v2_validation_comparison':{'split':'validation','exact_join_cost_units':exact_val_cost,
            'v2_cost_units':v2_val_cost,'v2_not_worse_than_exact':v2_val_cost<=exact_val_cost,
            'selected_parameters':v2_params,'grid_results':v2_grid},
          'rule_v1_validation_tuning':{'split':'validation','objective':'FP*10 + FN_no_match*3 + REVIEW*1',
            'selected_parameters':v1_params,'grid_results':v1_grid},
          'systems':outputs,'paired_differences_a2_minus_baseline':paired,
          'manual_workload_bootstrap':workload,'manual_workload_comparison_vs_a2':workload_comparison}
    output=ROOT/'reports/benchmarks/baselines.json'
    output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    sdata=json.loads(sentinel.read_text(encoding='utf-8')); sdata['completed_utc']=datetime.now(timezone.utc).isoformat()
    sdata['output']=str(output.relative_to(ROOT)); sentinel.write_text(json.dumps(sdata,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(output),'override':bool(override),'datasets':{
      ds:{s:{'cost':x['systems'][s]['overall']['cost_per_1000_source_records'],
             'f1':x['systems'][s]['overall']['f1']} for s in SYSTEMS}
      for ds,x in result['datasets'].items()}},indent=2),flush=True)

if __name__=='__main__': main()
