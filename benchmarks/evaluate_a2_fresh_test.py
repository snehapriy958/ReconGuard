"""One-shot evaluation on the second, independently generated A2 test batches."""
from __future__ import annotations
import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from scipy.stats import beta

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from benchmarks.evaluate_a2_test import metric_pack, exact_conflict_rate, N_BOOT, FP_COST, FN_COST, REVIEW_COST

TYPES=("one_to_one","one_to_many","many_to_one")
BACKEND_MINILM="sentence-transformers/all-MiniLM-L6-v2"
BACKEND_NGRAM="fallback_ngram_hash"
V1_HIGH,V1_LOW=.85,.50
CHOSEN_HIGH,CHOSEN_LOW=.90,1/3

def model_specs(ds, ngram_df, minilm_df):
    v1=joblib.load(ROOT/'models/reconlens_phase4_final.joblib')
    chosen=joblib.load(ROOT/'models/reconguard_a2_realistic_seed42_ngram.joblib')
    first_ng=joblib.load(ROOT/'models'/f'reconguard_a2_{ds}_seed42_ngram.joblib')
    first_mi=joblib.load(ROOT/'models'/f'reconguard_a2_{ds}_seed42.joblib')
    ng_report=json.loads((ROOT/'reports/benchmarks'/f'a2_calibration_{ds}_seed42_ngram.json').read_text(encoding='utf-8'))
    mi_report=json.loads((ROOT/'reports/benchmarks'/f'a2_calibration_{ds}_seed42.json').read_text(encoding='utf-8'))
    # Original policy thresholds are read from validation calibration reports, never from prior test results.
    ng_t=ng_report['selected_thresholds']; mi_t=mi_report['selected_thresholds']
    xng=ngram_df[chosen['feature_cols']].to_numpy(dtype=np.float64)
    xmi=minilm_df[first_mi['feature_cols']].to_numpy(dtype=np.float64)
    xv1=ngram_df[v1['feature_cols']].to_numpy(dtype=np.float64)
    p_v1=v1['calibrator'].predict_proba(xv1)[:,1]
    p_choice=chosen['calibrator'].predict_proba(xng)[:,1]
    p_first_ng=first_ng['calibrator'].predict_proba(xng)[:,1]
    p_first_mi=first_mi['calibrator'].predict_proba(xmi)[:,1]
    return {
      'chosen_A2_ngram_theoretical':(p_choice,CHOSEN_HIGH,CHOSEN_LOW,BACKEND_NGRAM,'chosen'),
      'v1_frozen_own_backend_thresholds':(p_v1,V1_HIGH,V1_LOW,BACKEND_NGRAM,'v1'),
      'A2_ngram_first_round_superseded_policy':(p_first_ng,float(ng_t['high']),float(ng_t['low']),BACKEND_NGRAM,'first_ngram'),
      'A2_MiniLM_first_round_superseded_policy':(p_first_mi,float(mi_t['high']),float(mi_t['low']),BACKEND_MINILM,'first_minilm')}

def exact_fdr_upper(fp:int, auto:int, confidence:float=.95)->float:
    if auto<=0: return 1.0
    return float(beta.ppf(confidence,fp+1,auto-fp)) if fp<auto else 1.0

def evaluate_one(frame,prob,high,low,anchor_index,row_block,unique_anchor_count,unique_block_count,
                 ledger_records,settlement_records,seed):
    y=frame.label.to_numpy(np.int8); n=len(y)
    source_records=ledger_records+settlement_records
    cohorts=[('overall',np.ones(n,dtype=bool))]+[(t,frame.relationship_type.to_numpy()==t) for t in TYPES]
    _,score_groups=np.unique(prob,return_inverse=True)
    result={}
    overall_draws={}
    for cohort,mask in cohorts:
        yy,pp=y[mask],prob[mask]; groups=score_groups[mask]
        point=metric_pack(yy,pp,high,low,score_groups=groups)
        point_metrics={k:float(point[k]) for k in ('precision','recall','f1','roc_auc','pr_auc','brier','ece')}
        point_metrics['cost_per_1000_source_records']=float(point['cost_total'])*1000/source_records
        point_metrics.update({'n':int(mask.sum()),'positives':int(yy.sum()),'negatives':int(mask.sum()-yy.sum())})
        anchor_draws={k:[] for k in (*('precision','recall','f1','roc_auc','pr_auc','brier','ece'),'cost_per_1000_source_records')}
        block_draws={k:[] for k in anchor_draws}
        rng=np.random.default_rng(seed+len(cohort))
        for _ in range(N_BOOT):
            for unit_name,n_units,index,dest in (
              ('anchor',unique_anchor_count,anchor_index,anchor_draws),
              ('date_block',unique_block_count,row_block,block_draws)):
                mult=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units).astype(np.float64)
                w=mult[index][mask]
                scored=metric_pack(yy,pp,high,low,weights=w,score_groups=groups)
                for key in ('precision','recall','f1','roc_auc','pr_auc','brier','ece'):
                    dest[key].append(float(scored[key]))
                dest['cost_per_1000_source_records'].append(float(scored['cost_total'])*1000/source_records)
        ci={}
        for key,vals in anchor_draws.items():
            ai=np.quantile(vals,[.025,.975]).tolist(); bi=np.quantile(block_draws[key],[.025,.975]).tolist()
            ci[key]={'anchor_transaction':ai,'14_day_block':bi,'headline_wider':[min(ai[0],bi[0]),max(ai[1],bi[1])]}
        point_metrics['ci95']=ci
        if cohort=='overall': result['overall']=point_metrics; overall_draws={'anchor':anchor_draws,'block':block_draws}
        else: result.setdefault('by_relationship_type',{})[cohort]=point_metrics
    highmask=prob>=high; lowmask=prob<low; review=~(highmask|lowmask)
    fp=int(((y==0)&highmask).sum()); tp=int(((y==1)&highmask).sum()); fn=int(((y==1)&lowmask).sum())
    cost=FP_COST*fp+FN_COST*fn+REVIEW_COST*int(review.sum()); auto=int(highmask.sum())
    cost_a=np.asarray(overall_draws['anchor']['cost_per_1000_source_records']); cost_b=np.asarray(overall_draws['block']['cost_per_1000_source_records'])
    policy={"auto_matches":auto,"true_positives":tp,"false_positives":fp,"false_negatives":fn,
      "reviews":int(review.sum()),"likely_no_match":int(lowmask.sum()),"auto_match_rate":float(highmask.mean()),
      "auto_match_precision":tp/max(auto,1),"auto_match_fdr_upper_95_one_sided_clopper_pearson":exact_fdr_upper(fp,auto),
      "cost_units":cost,"cost_per_1000_source_records":cost*1000/source_records,
      "cost_per_1000_source_records_ci95":{"anchor_transaction":np.quantile(cost_a,[.025,.975]).tolist(),
        "14_day_block":np.quantile(cost_b,[.025,.975]).tolist(),"headline_wider":[min(np.quantile(cost_a,.025),np.quantile(cost_b,.025)),max(np.quantile(cost_a,.975),np.quantile(cost_b,.975))]},
      "outcomes":{"high_confidence_match":auto,"needs_review":int(review.sum()),"likely_no_match":int(lowmask.sum())},
      "conflicts":exact_conflict_rate(frame,highmask,ledger_records,settlement_records)}
    result['policy']=policy
    return result

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--dataset',choices=('realistic','structural_enriched'),required=True)
    ap.add_argument('--seed',type=int,required=True); ap.add_argument('--allow-repeat',action='store_true'); args=ap.parse_args()
    suffix='realistic' if args.dataset=='realistic' else 'enriched'
    data_root=ROOT/'data/benchmarks'/f'a2_fresh_{suffix}_seed{args.seed}'
    state=ROOT/'data/benchmarks/.state'; state.mkdir(parents=True,exist_ok=True)
    sentinel=state/f'fresh_test_evaluation_{args.dataset}_seed{args.seed}.json'
    if sentinel.exists() and not args.allow_repeat: raise SystemExit(f'Refusing second fresh test evaluation; pass --allow-repeat. sentinel={sentinel}')
    override=bool(sentinel.exists() and args.allow_repeat)
    sentinel.write_text(json.dumps({'dataset':args.dataset,'seed':args.seed,'started_utc':datetime.now(timezone.utc).isoformat(),
      'allow_repeat_override':override,'command_override_logged':override})+'\n',encoding='utf-8')
    print(f'FRESH_TEST_START dataset={args.dataset} seed={args.seed} allow_repeat_override={override}',flush=True)
    ng=pd.read_parquet(data_root/'ngram/features.parquet'); mi=pd.read_parquet(data_root/'minilm/features.parquet')
    if not np.array_equal(ng.ledger_public_id.astype(str).to_numpy(),mi.ledger_public_id.astype(str).to_numpy()):
        raise RuntimeError('fresh ngram and MiniLM candidate sets do not align')
    if not np.array_equal(ng.label.to_numpy(),mi.label.to_numpy()): raise RuntimeError('fresh backend labels differ')
    ledger=pd.read_csv(data_root/'ngram/ledger.csv'); settlement=pd.read_csv(data_root/'ngram/settlement.csv')
    nrecords=len(ledger)+len(settlement); y=ng.label.to_numpy(np.int8)
    anchors,anchor_index=np.unique(ng.anchor_transaction_id.astype(str).to_numpy(),return_inverse=True)
    dm=ledger.set_index('ledger_id').txn_date.astype(str).to_dict()
    dates=pd.to_datetime([min(dm[z] for z in item.split('|')) for item in ng.ledger_public_id])
    blocks=((dates-dates.min()).days//14).to_numpy(); unique_blocks=len(np.unique(blocks))
    specs=model_specs(args.dataset,ng,mi); models={}
    for name,(prob,high,low,backend,kind) in specs.items():
        result=evaluate_one(ng,np.asarray(prob),high,low,anchor_index,blocks,len(anchors),unique_blocks,len(ledger),len(settlement),seed=args.seed+sum(map(ord,name)))
        result['thresholds']={'high':high,'low':low}; result['feature_backend']=backend
        result['policy_label']=('chosen new policy' if kind=='chosen' else ('frozen v1 thresholds' if kind=='v1' else 'first-round A2 superseded policy with original thresholds'))
        models[name]=result
    output={"dataset":args.dataset,"seed":args.seed,"test_status":"clean second test batch; first test batches informed threshold diagnosis and are retained separately",
      "first_test_batch_label":"first test batches informed threshold diagnosis; see existing a2_test_*_seed42.json reports, retained unchanged",
      "clean_test_batch_label":"new independent test generated after the validation choice was committed",
      "test_evaluated_once":True,"allow_repeat_override":override,"n_candidates":len(ng),"positives":int(y.sum()),"negatives":int(len(y)-y.sum()),
      "positive_rate":float(y.mean()),"source_records":nrecords,"records_per_day":3,"structural_share_requested":.14 if args.dataset=='realistic' else .26,
      "bootstrap_resamples":N_BOOT,"confidence_level":.95,"cost_rate_denominator_source_records":1000,
      "first_test_batch_reference":{"label":"diagnosis-informed first test batch","seed":42,"reports":[f"reports/benchmarks/a2_test_{args.dataset}_seed42.json",f"reports/benchmarks/a2_test_{args.dataset}_seed42_ngram.json"]},
      "bootstrap_units":["anchor ground-truth transaction ID","contiguous 14-day date band"],
      "headline_ci":"wider envelope of anchor and date-block 95% intervals",
      "models":models,"conflict_resolution_note":"All high-confidence candidate decisions remain in the append-only audit. Per-record outcome aggregation applies precedence, while conflicting high-confidence groups remain visible.",
      "model_artifacts_unchanged":True}
    out=ROOT/'reports/benchmarks'/f'a2_fresh_test_{args.dataset}_seed{args.seed}.json'; out.write_text(json.dumps(output,indent=2)+'\n',encoding='utf-8')
    data=json.loads(sentinel.read_text(encoding='utf-8')); data['completed_utc']=datetime.now(timezone.utc).isoformat(); data['output']=str(out.relative_to(ROOT)); sentinel.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(out),'allow_repeat_override':override},indent=2),flush=True)

if __name__=='__main__': main()
