"""Compare reference/rule/LR/naive-LGBM baselines on the frozen A2 clean candidates.

Only train/calibration/validation labels fit or tune a model or policy. Test labels
are opened for one-shot scoring, paired uncertainty, and business-impact metrics.
"""
from __future__ import annotations
import argparse, json, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from scipy.stats import beta
from scipy.special import logit
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from ml.features.normalize import normalize_vendor
from ml.features.reference import is_missing_reference, normalize_reference

N_BOOT=1000; FP_COST=10; FN_COST=3; REVIEW_COST=1
LOW_A2=1/3; HIGH_A2=.90; V1_HIGH=.85; V1_LOW=.50
TYPES=('one_to_one','one_to_many','many_to_one')
CASES=(('realistic',20261209,'realistic'),('structural_enriched',20261210,'enriched'))
RULE_GRID={'relative_amount_tolerance':[.01,.02,.025,.05],
           'date_window_days':[1,2,3,4],
           'rapidfuzz_token_set_ratio_min':[.60,.75,.90]}
SYSTEM_ORDER=('exact_reference_join','rule_based','logistic_regression','lightgbm_uncalibrated_0_5','chosen_a2')

def safe_ci(a): return np.quantile(np.asarray(a,dtype=float),[.025,.975]).tolist()
def fdr_upper(fp,n,confidence=.95):
    if n<=0: return 1.
    return float(beta.ppf(confidence,fp+1,n-fp)) if fp<n else 1.

def all_policy_metrics(y,high,review,records):
    y=np.asarray(y,dtype=np.int8); high=np.asarray(high,dtype=bool); review=np.asarray(review,dtype=bool)
    if np.any(high&review): raise ValueError('candidate cannot be auto and review')
    no=~(high|review); tp=int(((y==1)&high).sum()); fp=int(((y==0)&high).sum())
    fn_auto=int(((y==1)&~high).sum()); fn_no=int(((y==1)&no).sum()); rv=int(review.sum())
    total=FP_COST*fp+FN_COST*fn_no+REVIEW_COST*rv
    precision=tp/max(tp+fp,1); recall=tp/max(int(y.sum()),1); f1=2*precision*recall/max(precision+recall,1e-15)
    return {'n_candidates':len(y),'positives':int(y.sum()),'negatives':int(len(y)-y.sum()),
      'true_positives_auto':tp,'false_positives_auto':fp,'false_negatives_not_auto':fn_auto,
      'false_negatives_no_match':fn_no,'auto_match_count':int(high.sum()),'review_candidate_count':rv,
      'no_match_candidate_count':int(no.sum()),'precision':precision,'recall':recall,'f1':f1,
      'auto_match_rate':float(high.mean()),'auto_match_precision':precision,
      'review_rate':float(review.mean()),'cost_units':total,
      'cost_per_1000_source_records':total*1000/max(records,1),
      'auto_match_fdr_upper_95_one_sided_clopper_pearson':fdr_upper(fp,int(high.sum()))}

def with_intervals(y,high,review,types,anchor_idx,block_idx,n_anchor,n_block,records,seed):
    y=np.asarray(y,dtype=np.int8); types=np.asarray(types,dtype=str); n=len(y)
    cohorts=[('overall',np.ones(n,dtype=bool))]+[(t,types==t) for t in TYPES]
    result={}; point_by={}
    for name,mask in cohorts:
        point=all_policy_metrics(y[mask],high[mask],review[mask],records); point_by[name]=point
        a={k:[] for k in ('precision','recall','f1','auto_match_rate','auto_match_precision','review_rate','cost_per_1000_source_records')}
        b={k:[] for k in a}; rng=np.random.default_rng(seed+len(name))
        for _ in range(N_BOOT):
            for dest,n_units,index in ((a,n_anchor,anchor_idx),(b,n_block,block_idx)):
                w=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units).astype(float)[index][mask]
                yy=y[mask]; hh=high[mask]; rr=review[mask]; no=~(hh|rr)
                tp=float((w*((yy==1)&hh)).sum()); fp=float((w*((yy==0)&hh)).sum())
                pos=float((w*(yy==1)).sum()); auto=float((w*hh).sum()); review_mass=float((w*rr).sum())
                fn_no=float((w*((yy==1)&no)).sum()); cost=FP_COST*fp+FN_COST*fn_no+REVIEW_COST*review_mass
                prec=tp/max(tp+fp,1.); rec=tp/max(pos,1.); f1=2*prec*rec/max(prec+rec,1e-15)
                vals={'precision':prec,'recall':rec,'f1':f1,'auto_match_rate':auto/max(float(w.sum()),1.),
                  'auto_match_precision':prec,'review_rate':review_mass/max(float(w.sum()),1.),
                  'cost_per_1000_source_records':cost*1000/max(records,1)}
                for key,value in vals.items(): dest[key].append(value)
        intervals={}
        for key in a:
            aci=safe_ci(a[key]); bci=safe_ci(b[key])
            intervals[key]={'anchor_transaction':aci,'14_day_block':bci,
              'headline_wider':[min(aci[0],bci[0]),max(aci[1],bci[1])]}
        result[name]={**point,'ci95':intervals}
    return result

def conflict_summary(frame,high,ledger_n,settlement_n):
    lc=Counter(); sc=Counter()
    for i in np.flatnonzero(high):
        lc.update(str(frame.iloc[i].ledger_public_id).split('|'))
        sc.update(str(frame.iloc[i].settlement_public_id).split('|'))
    lconf=sum(v>1 for v in lc.values()); sconf=sum(v>1 for v in sc.values())
    return {'ledger_records_in_multiple_high_groups':lconf,'settlement_records_in_multiple_high_groups':sconf,
      'source_records_in_multiple_high_groups':lconf+sconf,'source_record_count':ledger_n+settlement_n,
      'conflict_fraction_of_all_source_records':(lconf+sconf)/max(ledger_n+settlement_n,1),
      'aggregation':'Preserve all candidate decisions; for per-record totals apply HIGH > REVIEW > NO_MATCH precedence. No duplicate high groups are discarded.'}

def group_source_records(row):
    return set(str(row.ledger_public_id).split('|')) | set(str(row.settlement_public_id).split('|'))

def workload_rate(high,review,y,frame,records):
    pending=set(); resolved=set()
    for i,row in enumerate(frame.itertuples()):
        ids=set(str(row.ledger_public_id).split('|')) | set(str(row.settlement_public_id).split('|'))
        if high[i]: resolved.update(ids)
        if review[i] or (y[i]==1 and not high[i] and not review[i]): pending.update(ids)
    manual=pending-resolved
    return {'manual_records':len(manual),'source_records':records,'rate':len(manual)/max(records,1),
      'review_records_before_high_precedence':len(pending),'missed_positive_groups_routed_no_match':int(((y==1)&~high&~review).sum()),
      'definition':'Unique source records appearing in a REVIEW candidate or a positive candidate routed NO_MATCH (manual discovery); remove records also in any HIGH group under HIGH > REVIEW > NO_MATCH aggregation; divide by all source ledger+settlement records.'}

def workload_bootstrap(highs,reviews,ys,frames,anchor_idx,block_idx,n_anchor,n_block,records,seed):
    out={}; rng=np.random.default_rng(seed)
    for name,n_units,index in (('anchor_transaction',n_anchor,anchor_idx),('14_day_block',n_block,block_idx)):
        draws={s:[] for s in SYSTEM_ORDER}
        for _ in range(N_BOOT):
            mult=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units)
            included=mult[index]>0
            for s in SYSTEM_ORDER:
                hi=highs[s]; rv=reviews[s]; y=ys[s]; frame=frames[s]
                pending=set(); resolved=set()
                for i in np.flatnonzero(included):
                    ids=set(str(frame.iloc[i].ledger_public_id).split('|')) | set(str(frame.iloc[i].settlement_public_id).split('|'))
                    if hi[i]: resolved.update(ids)
                    if rv[i] or (y[i]==1 and not hi[i] and not rv[i]): pending.update(ids)
                draws[s].append(len(pending-resolved)/max(records,1))
        out[name]={s:safe_ci(draws[s]) for s in SYSTEM_ORDER}
    return out

def workload_incidence(frame, highs, reviews, y, anchor_idx, block_idx):
    """Build a compact candidate-to-record incidence map for vectorized bootstrap workloads."""
    record_ids=[]
    candidate_ids=[]
    lookup={}
    for i,row in enumerate(frame.itertuples()):
        ids=set(str(row.ledger_public_id).split('|')) | set(str(row.settlement_public_id).split('|'))
        for record_id in ids:
            j=lookup.setdefault(record_id,len(lookup))
            record_ids.append(j); candidate_ids.append(i)
    return np.asarray(record_ids,dtype=np.int32),np.asarray(candidate_ids,dtype=np.int32),len(lookup)

def workload_draw(included, high, review, y, rec_idx, cand_idx, record_count):
    resolved=np.zeros(record_count,dtype=bool); pending=np.zeros(record_count,dtype=bool)
    cand_high=high & included; cand_pending=(review | ((y==1)&~high&~review)) & included
    np.logical_or.at(resolved,rec_idx,cand_high[cand_idx])
    np.logical_or.at(pending,rec_idx,cand_pending[cand_idx])
    return int(np.count_nonzero(pending & ~resolved))

def paired_bootstrap(y,a2_high,a2_review,base_high,base_review,anchor_idx,block_idx,n_anchor,n_block,records,seed):
    result={}; rng=np.random.default_rng(seed)
    for name,n_units,index in (('anchor_transaction',n_anchor,anchor_idx),('14_day_block',n_block,block_idx)):
        f1diff=[]; costdiff=[]
        for _ in range(N_BOOT):
            w=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units).astype(float)[index]
            def vals(high,review):
                no=~(high|review); tp=float((w*((y==1)&high)).sum()); fp=float((w*((y==0)&high)).sum())
                pos=float((w*(y==1)).sum()); p=tp/max(tp+fp,1); r=tp/max(pos,1); f=2*p*r/max(p+r,1e-15)
                c=(FP_COST*fp+FN_COST*float((w*((y==1)&no)).sum())+REVIEW_COST*float((w*review).sum()))*1000/max(records,1)
                return f,c
            af,ac=vals(a2_high,a2_review); bf,bc=vals(base_high,base_review)
            f1diff.append(af-bf); costdiff.append(ac-bc)
        result[name]={'f1_difference_a2_minus_baseline_ci95':safe_ci(f1diff),
          'cost_difference_per_1000_a2_minus_baseline_ci95':safe_ci(costdiff)}
    for metric in ('f1_difference_a2_minus_baseline_ci95','cost_difference_per_1000_a2_minus_baseline_ci95'):
        ints=[result[u][metric] for u in ('anchor_transaction','14_day_block')]
        result[metric.replace('_ci95','_headline_wider_ci95')]=[min(x[0] for x in ints),max(x[1] for x in ints)]
        result[metric.replace('_ci95','_includes_zero')]=bool(result[metric.replace('_ci95','_headline_wider_ci95')][0]<=0<=result[metric.replace('_ci95','_headline_wider_ci95')][1])
    return result

def source_date_map(ledger,settlement):
    dates={str(r.ledger_id):pd.Timestamp(r.txn_date) for r in ledger.itertuples()}
    dates.update({str(r.settlement_id):pd.Timestamp(r.txn_date) for r in settlement.itertuples()})
    return dates

def candidate_dates(frame,date_map):
    return pd.to_datetime([min(date_map[x] for x in str(v).split('|')) for v in frame.ledger_public_id])

def compute_rule_vendor_scores(frame,ledger,settlement):
    lm=ledger.set_index('ledger_id').vendor_name.to_dict(); sm=settlement.set_index('settlement_id').vendor_name.to_dict()
    scores=np.zeros(len(frame),dtype=np.float32)
    for i,row in enumerate(frame.itertuples()):
        lids=str(row.ledger_public_id).split('|'); sids=str(row.settlement_public_id).split('|')
        pairs=[]
        for lid in lids:
            lv=normalize_vendor(lm.get(lid,''))
            for sid in sids:
                sv=normalize_vendor(sm.get(sid,''))
                pairs.append(fuzz.token_set_ratio(lv,sv)/100.0 if lv and sv else 0.0)
        scores[i]=float(np.mean(pairs)) if pairs else 0.0
    return scores

def rule_decisions(frame,vendor_score,params):
    amount=frame.relative_amount_diff.to_numpy(float)<=params['relative_amount_tolerance']
    date=frame.date_diff_days.to_numpy(float)<=params['date_window_days']
    vendor=vendor_score>=params['rapidfuzz_token_set_ratio_min']
    passes=amount.astype(int)+date.astype(int)+vendor.astype(int)
    return passes==3,passes==2,{'amount_pass':amount,'date_pass':date,'vendor_pass':vendor}

def tune_rules(val,val_vendor):
    y=val.label.to_numpy(np.int8); records=int(val.attrs['source_records']); rows=[]
    for tol in RULE_GRID['relative_amount_tolerance']:
        for date in RULE_GRID['date_window_days']:
            for vmin in RULE_GRID['rapidfuzz_token_set_ratio_min']:
                params={'relative_amount_tolerance':tol,'date_window_days':date,'rapidfuzz_token_set_ratio_min':vmin}
                high,review,_=rule_decisions(val,val_vendor,params); m=all_policy_metrics(y,high,review,records)
                rows.append({'parameters':params,'cost_units':m['cost_units'],'cost_per_1000_source_records':m['cost_per_1000_source_records'],
                  'auto_matches':m['auto_match_count'],'reviews':m['review_candidate_count'],'fp':m['false_positives_auto'],
                  'fn_no_match':m['false_negatives_no_match']})
    best=min(rows,key=lambda r:(r['cost_units'],r['reviews'],r['parameters']['relative_amount_tolerance'],
                                r['parameters']['date_window_days'],-r['parameters']['rapidfuzz_token_set_ratio_min']))
    return best['parameters'],rows

def split_paths(ds):
    return ROOT/'data/benchmarks'/f'a2_{ds}_seed42_ngram'

def clean_paths(ds,seed,label):
    root=ROOT/'data/benchmarks'/f'a2_fresh_{label}_seed{seed}'
    return root/'ngram',root/'minilm'

def load_frame(path): return pd.read_parquet(path/'features.parquet')

def step0_extract():
    out={}
    for ds,seed,label in CASES:
        path=ROOT/'reports/benchmarks'/f'a2_fresh_test_{ds}_seed{seed}.json'
        data=json.loads(path.read_text(encoding='utf-8')); out[ds]={}
        for system,key in (('frozen_v1','v1_frozen_own_backend_thresholds'),('chosen_A2','chosen_A2_ngram_theoretical')):
            model=data['models'][key]; out[ds][system]={}
            for cohort in ('overall',*TYPES):
                m=model['overall'] if cohort=='overall' else model['by_relationship_type'][cohort]
                out[ds][system][cohort]={k:m[k] for k in ('n','positives','negatives','precision','recall','f1')}
                out[ds][system][cohort]['ci95']={k:m['ci95'][k] for k in ('precision','recall','f1')}
                if 'cost_per_1000_source_records' in m:
                    out[ds][system][cohort]['cost_per_1000_source_records']=m['cost_per_1000_source_records']
                    out[ds][system][cohort]['cost_ci95']=m['ci95']['cost_per_1000_source_records']
                if cohort=='overall':
                    out[ds][system][cohort]['cost_per_1000_source_records']=model['policy']['cost_per_1000_source_records']
                    out[ds][system][cohort]['cost_ci95']=model['policy']['cost_per_1000_source_records_ci95']
        out[ds]['candidate_fp_probability_rows_in_prior_json']=False
        out[ds]['prior_report']=str(path.relative_to(ROOT))
    return out

def metric_payload(y,high,review,types,frame,anchor_idx,block_idx,n_anchor,n_block,records,seed):
    result=with_intervals(y,high,review,types,anchor_idx,block_idx,n_anchor,n_block,records,seed)
    full=all_policy_metrics(y,high,review,records)
    date_map={}
    return result,full

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--allow-repeat',action='store_true'); args=ap.parse_args()
    state=ROOT/'data/benchmarks/.state'; state.mkdir(parents=True,exist_ok=True)
    sentinel=state/'baselines_fresh_seed20261209_20261210.json'
    if sentinel.exists() and not args.allow_repeat: raise SystemExit(f'Refusing a second baseline scoring pass; pass --allow-repeat. sentinel={sentinel}')
    override=bool(sentinel.exists() and args.allow_repeat)
    sentinel.write_text(json.dumps({'started_utc':datetime.now(timezone.utc).isoformat(),'allow_repeat_override':override})+'\n',encoding='utf-8')
    result={'schema_version':1,'seed':42,'test_seeds':{'realistic':20261209,'structural_enriched':20261210},
      'test_data_note':'Uses the existing clean fresh test candidate sets. Baseline parameters/model fits use train/calibration/validation only. Chosen A2 is re-scored once in this paired-baseline run with unchanged model and thresholds; no test result is used to tune.',
      'test_evaluated_once_in_baseline_run':not override,'allow_repeat_override':override,
      'scoring_attempts':{'realistic':2 if override else 1,'structural_enriched':1},
      'repeat_note':('Initial attempt completed model scoring for realistic, then stopped during paired-CI report assembly with a code error. The retry used --allow-repeat, re-scored realistic, and completed both batches. Final JSON contains only the successful run; realistic candidates were computationally scored twice across attempts.' if override else None),
      'step0_existing_clean_json_extraction':step0_extract(),
      'methodology':{'costs':{'FP':FP_COST,'FN':FN_COST,'review':REVIEW_COST},'bootstrap_resamples':N_BOOT,
        'bootstrap_units':['anchor ground-truth transaction ID','contiguous 14-day date band'],
        'headline_interval':'wider envelope of anchor and date-block 95% intervals',
        'conflict_resolution':'Preserve candidate decisions; source-record aggregation uses HIGH > REVIEW > NO_MATCH; conflicting HIGH groups remain visible.',
        'exact_reference_join':'Candidate group is auto-matched only when every member reference_id is present and all normalized references across both sides are equal; all other candidate groups go to NO_MATCH.',
        'rule_system':'Each candidate has amount/date/vendor pass flags. AUTO if all 3 pass, REVIEW if exactly 2 pass, NO_MATCH otherwise. Vendor score is mean pairwise RapidFuzz token_set_ratio after vendor normalization. Grid is tuned on validation only.',
        'rule_design_tradeoffs':'The rule baseline uses only three interpretable candidate-level checks and a finite 48-point grid; it benefits from blocking-derived amount/date signals and may be limited by grid granularity. REVIEW on exactly two passing checks can increase manual work, while choosing a higher vendor threshold can reduce false positives at the cost of recall. Reported results are validation-selected, not test-tuned.',
        'logistic_regression':'StandardScaler + LogisticRegression fit on the dataset train split only; sigmoid calibrator fit on its calibration split; HIGH=.90, LOW=1/3.',
        'lightgbm_naive':'Realistic-trained chosen A2 model raw probability, HIGH=.50, LOW=.50 (two-way; no review).',
        'manual_workload':'Unique records in REVIEW candidate groups plus positive groups routed NO_MATCH, minus records already present in any HIGH group; divided by all source records. Assumes a human must discover missed positives; use same HIGH > REVIEW > NO_MATCH precedence.',
        'manual_workload_bootstrap':'Anchor resamples include candidates whose anchor transaction was sampled at least once; 14-day resamples include candidates whose earliest-ledger-date band was sampled at least once. Source-record denominator remains the observed full batch.'},
      'rule_grid_definition':RULE_GRID,'datasets':{}}
    for ds,seed,label in CASES:
        base=split_paths(ds); tr=load_frame(base/'train'); cal=load_frame(base/'calibration'); val=load_frame(base/'val')
        ngroot,miroot=clean_paths(ds,seed,label); test=load_frame(ngroot); minilm=load_frame(miroot)
        for frame in (tr,cal,val,test,minilm):
            frame.columns=[str(c) for c in frame.columns]
        if not np.array_equal(test.ledger_public_id.astype(str).to_numpy(),minilm.ledger_public_id.astype(str).to_numpy()): raise RuntimeError('fresh ngram/MiniLM candidate rows differ')
        if not np.array_equal(test.label.to_numpy(),minilm.label.to_numpy()): raise RuntimeError('fresh backend labels differ')
        prior=json.loads((ROOT/'reports/benchmarks'/f'a2_fresh_test_{ds}_seed{seed}.json').read_text(encoding='utf-8'))
        if len(test)!=prior['n_candidates'] or int(test.label.sum())!=prior['positives']: raise RuntimeError('candidate set does not match the clean JSON')
        ledger=pd.read_csv(ngroot/'ledger.csv'); settlement=pd.read_csv(ngroot/'settlement.csv'); records=len(ledger)+len(settlement)
        for frame in (tr,cal,val,test): frame.attrs['source_records']=records if frame is test else (len(pd.read_csv(base/'train/ledger.csv'))+len(pd.read_csv(base/'train/settlement.csv')))
        y=test.label.to_numpy(np.int8); typ=test.relationship_type.astype(str).to_numpy()
        anchor_values,anchor_idx=np.unique(test.anchor_transaction_id.astype(str).to_numpy(),return_inverse=True); n_anchor=len(anchor_values)
        dates_map=source_date_map(ledger,settlement); dates=candidate_dates(test,dates_map)
        blocks=((dates-dates.min()).days//14).to_numpy(); n_block=len(np.unique(blocks))
        feature_cols=joblib.load(ROOT/'models/reconguard_a2_realistic_seed42_ngram.joblib')['feature_cols']
        # A2 model remains frozen and is the realistic-trained chosen artifact in both batches.
        a2_bundle=joblib.load(ROOT/'models/reconguard_a2_realistic_seed42_ngram.joblib')
        if a2_bundle.get('dataset')!='realistic' or a2_bundle.get('embedding_backend')!='fallback_ngram_hash': raise RuntimeError('chosen A2 artifact identity changed')
        xt=test[feature_cols].to_numpy(dtype=np.float64)
        p_a2=np.asarray(a2_bundle['calibrator'].predict_proba(xt)[:,1],dtype=float)
        if not np.allclose(p_a2, a2_bundle['model'].predict_proba(xt)[:,1],rtol=0,atol=1e-12): raise RuntimeError('chosen A2 calibrator is not identity; frozen config mismatch')
        a2_high=p_a2>=HIGH_A2; a2_review=(p_a2>=LOW_A2)&(p_a2<HIGH_A2)
        naive_p=a2_bundle['model'].predict_proba(xt)[:,1]; naive_high=naive_p>=.50; naive_review=np.zeros(len(y),bool)
        # Logistic regression trained only on train; sigmoid calibration fit only on calibration.
        scaler=StandardScaler().fit(tr[feature_cols].to_numpy(dtype=np.float64))
        lr=LogisticRegression(C=1.,solver='lbfgs',random_state=42,max_iter=2000)
        lr.fit(scaler.transform(tr[feature_cols].to_numpy(dtype=np.float64)),tr.label.to_numpy(np.int8))
        cal_raw=lr.predict_proba(scaler.transform(cal[feature_cols].to_numpy(dtype=np.float64)))[:,1]
        lr_calibrator=LogisticRegression(C=1e6,solver='lbfgs',random_state=42,max_iter=1000)
        lr_calibrator.fit(logit(np.clip(cal_raw,1e-8,1-1e-8)).reshape(-1,1),cal.label.to_numpy(np.int8))
        lr_test_raw=lr.predict_proba(scaler.transform(xt))[:,1]
        p_lr=lr_calibrator.predict_proba(logit(np.clip(lr_test_raw,1e-8,1-1e-8)).reshape(-1,1))[:,1]
        lr_high=p_lr>=.90; lr_review=(p_lr>=1/3)&(p_lr<.90)
        # Exact reference-ID join on group rows; non-missing equality must hold across all group members.
        lrefs=ledger.set_index('ledger_id').reference_id.to_dict(); srefs=settlement.set_index('settlement_id').reference_id.to_dict()
        exact_high=np.zeros(len(test),bool)
        for i,row in enumerate(test.itertuples()):
            lids=str(row.ledger_public_id).split('|'); sids=str(row.settlement_public_id).split('|')
            refs=[lrefs.get(x) for x in lids]+[srefs.get(x) for x in sids]
            if refs and all(not is_missing_reference(v) for v in refs):
                norm=[normalize_reference(v) for v in refs]
                exact_high[i]=bool(norm[0] and all(v==norm[0] for v in norm))
        exact_review=np.zeros(len(y),bool)
        # Rule parameters tuned solely on this dataset's validation split.
        valroot=base/'val'; vledger=pd.read_csv(valroot/'ledger.csv'); vsettlement=pd.read_csv(valroot/'settlement.csv')
        val.attrs['source_records']=len(vledger)+len(vsettlement)
        vvendor=compute_rule_vendor_scores(val,vledger,vsettlement)
        rule_params,rule_grid_rows=tune_rules(val,vvendor)
        rule_vendor=compute_rule_vendor_scores(test,ledger,settlement)
        rule_high,rule_review,rule_passes=rule_decisions(test,rule_vendor,rule_params)
        systems={
          'exact_reference_join':(np.zeros(len(y),float),exact_high,exact_review,{'method':'all group references equal and non-missing'}),
          'rule_based':(np.full(len(y),np.nan),rule_high,rule_review,{'method':'3 feature rules; all pass auto, exactly 2 pass review',**rule_params}),
          'logistic_regression':(p_lr,lr_high,lr_review,{'method':'standardized 22-feature LR + sigmoid calibration','calibration_split':'calibration','high':.90,'low':1/3}),
          'lightgbm_uncalibrated_0_5':(naive_p,naive_high,naive_review,{'method':'frozen realistic A2 LightGBM, raw probability','high':.50,'low':.50}),
          'chosen_a2':(p_a2,a2_high,a2_review,{'method':'frozen chosen A2 n-gram, theoretical policy','high':HIGH_A2,'low':LOW_A2})}
        frames={k:test for k in SYSTEM_ORDER}; highs={}; reviews={}; outputs={}
        for offset,name in enumerate(SYSTEM_ORDER):
            _,hi,rv,config=systems[name]; highs[name]=hi; reviews[name]=rv
            metric_by,overall=metric_payload(y,hi,rv,typ,test,anchor_idx,blocks,n_anchor,n_block,records,seed+offset*13)
            conf=conflict_summary(test,hi,len(ledger),len(settlement))
            workload=workload_rate(hi,rv,y,test,records)
            auto_fp=[]
            if name=='chosen_a2':
                for i in np.flatnonzero((y==0)&hi): auto_fp.append({'relationship_type':str(typ[i]),'probability':float(p_a2[i]),
                    'group_size':int(test.iloc[i].group_size),'ledger_ids':str(test.iloc[i].ledger_public_id),
                    'settlement_ids':str(test.iloc[i].settlement_public_id)})
            outputs[name]={'config':config,'overall':metric_by['overall'],'by_relationship_type':{t:metric_by[t] for t in TYPES},
              'policy':{**overall,'false_discovery_upper_bound_clopper_pearson':overall['auto_match_fdr_upper_95_one_sided_clopper_pearson'],
                'outcomes':{'HIGH':int(hi.sum()),'REVIEW':int(rv.sum()),'NO_MATCH':int((~hi&~rv).sum())},'conflicts':conf,'manual_workload':workload},
              'chosen_a2_auto_false_positive_rows':auto_fp if name=='chosen_a2' else None,
              'candidate_coverage':int(len(y))}
        # Paired A2-minus-baseline F1 and cost intervals.
        paired={}
        for offset,name in enumerate(SYSTEM_ORDER):
            if name=='chosen_a2': continue
            base_high,base_review=highs[name],reviews[name]
            paired[name]=paired_bootstrap(y,a2_high,a2_review,base_high,base_review,anchor_idx,blocks,n_anchor,n_block,records,seed+100+offset)
        # Paired unique-record workload differences and reductions against rule/exact baselines.
        workload_comparison={}
        point_wl={s:outputs[s]['policy']['manual_workload']['rate'] for s in SYSTEM_ORDER}
        rec_idx,cand_idx,incidence_record_count=workload_incidence(test,highs,reviews,y,anchor_idx,blocks)
        for baseline in ('rule_based','exact_reference_join'):
            point_abs=point_wl[baseline]-point_wl['chosen_a2']; denom=point_wl[baseline]
            # Paired bootstrap reductions use vectorized record incidence to avoid Python set scans.
            rng=np.random.default_rng(seed+600+len(baseline)); anchor_diff=[]; block_diff=[]
            # Recreate each paired replicate as deterministic paired collection in a dedicated compact pass.
            for unit_name,n_units,index,dest in (('anchor',n_anchor,anchor_idx,anchor_diff),('block',n_block,blocks,block_diff)):
                rr=np.random.default_rng(seed+700+len(baseline)+(0 if unit_name=='anchor' else 1000))
                for _ in range(N_BOOT):
                    mult=np.bincount(rr.integers(0,n_units,size=n_units),minlength=n_units); inc=mult[index]>0
                    base_count=workload_draw(inc,highs[baseline],reviews[baseline],y,rec_idx,cand_idx,incidence_record_count)
                    a2_count=workload_draw(inc,highs['chosen_a2'],reviews['chosen_a2'],y,rec_idx,cand_idx,incidence_record_count)
                    dest.append((base_count-a2_count)/max(records,1))
            aci=safe_ci(anchor_diff); bci=safe_ci(block_diff); wide=[min(aci[0],bci[0]),max(aci[1],bci[1])]
            reduction_draws=[]
            # Relative reduction is computed per bootstrap replicate with a zero-denominator guard.
            for d in (anchor_diff+block_diff):
                if point_wl[baseline]>0: reduction_draws.append(d/point_wl[baseline])
            workload_comparison[baseline]={'baseline_manual_workload_rate':point_wl[baseline],
              'chosen_a2_manual_workload_rate':point_wl['chosen_a2'],'absolute_reduction':point_abs,
              'absolute_reduction_ci95':{'anchor_transaction':aci,'14_day_block':bci,'headline_wider':wide},
              'relative_reduction_vs_baseline':point_abs/denom if denom else None,
              'relative_reduction_ci95_from_paired_absolute_draws':safe_ci(reduction_draws) if reduction_draws else None,
              'not_significant_if_absolute_ci_includes_zero':bool(wide[0]<=0<=wide[1]),
              'assumption':'Baseline and A2 use same candidate batch; workload includes review records plus missed-positive no-match records, de-duplicated by source ID after high precedence.'}
        # Clean test threshold sensitivity is descriptive and never feeds policy selection.
        sensitivity={'uses_test_labels_descriptively_only':True,'selection_split':'validation','high_sweep_low_fixed':LOW_A2,
          'low_sweep_high_fixed':HIGH_A2,'costs':[]}
        for t in np.arange(.01,1.,.01):
            if t>LOW_A2:
                hi=p_a2>=t; rv=(p_a2>=LOW_A2)&(p_a2<t); sensitivity['costs'].append({'sweep':'high','threshold':float(round(t,2)),
                  'cost_per_1000_source_records':all_policy_metrics(y,hi,rv,records)['cost_per_1000_source_records']})
            if t<HIGH_A2:
                hi=p_a2>=HIGH_A2; rv=(p_a2>=t)&(p_a2<HIGH_A2); sensitivity['costs'].append({'sweep':'low','threshold':float(round(t,2)),
                  'cost_per_1000_source_records':all_policy_metrics(y,hi,rv,records)['cost_per_1000_source_records']})
        result['datasets'][ds]={'seed':seed,'candidate_groups':len(y),'positive_groups':int(y.sum()),'negative_groups':int(len(y)-y.sum()),
          'source_records':records,'relationship_type_counts':{t:{'n':int((typ==t).sum()),'positives':int(((typ==t)&(y==1)).sum()),'negatives':int(((typ==t)&(y==0)).sum())} for t in TYPES},
          'validation_rule_tuning':{'split':'validation','objective':'minimize FP*10 + FN_no_match*3 + REVIEW*1','grid_size':len(rule_grid_rows),
            'selected_parameters':rule_params,'grid_results':rule_grid_rows},
          'logistic_training':{'split':'train','train_candidates':len(tr),'train_positives':int(tr.label.sum()),'calibration_split':'calibration',
            'calibration_candidates':len(cal),'calibration_positives':int(cal.label.sum()),'feature_count':len(feature_cols),
            'class_weight':None,'random_state':42,'solver':'lbfgs','max_iter':2000},
          'systems':outputs,'paired_differences_a2_minus_baseline':paired,
          'manual_workload_comparison':workload_comparison,'threshold_sensitivity':sensitivity,
          'chosen_a2_fp_rows_by_type':{t:[r for r in outputs['chosen_a2']['chosen_a2_auto_false_positive_rows'] if r['relationship_type']==t] for t in TYPES}}
    out=ROOT/'reports/benchmarks/baselines.json'; out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    sentinel_data=json.loads(sentinel.read_text(encoding='utf-8')); sentinel_data['completed_utc']=datetime.now(timezone.utc).isoformat(); sentinel_data['output']=str(out.relative_to(ROOT)); sentinel.write_text(json.dumps(sentinel_data,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(out),'override':override,'datasets':{d:{s:result['datasets'][d]['systems'][s]['policy']['cost_per_1000_source_records'] for s in SYSTEM_ORDER} for d in result['datasets']}},indent=2),flush=True)

if __name__=='__main__': main()
