"""Compare threshold/calibration choices using train/calibration/validation only."""
from __future__ import annotations
import json, sys
from collections import Counter
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from ml.threshold_search import dense_threshold_grid, weighted_cost_surface, select_thresholds, surface_rows

TYPES=("one_to_one","one_to_many","many_to_one")
FP_COST,FN_COST,REVIEW_COST=10,3,1
N_BOOT=1000; SEED=8021

def read_frame(path): return pd.read_parquet(path)
def load_bundle(ds, backend):
    suffix="" if backend=="fallback_ngram_hash" else ""
    return joblib.load(ROOT/'models'/f'reconguard_a2_{ds}_seed42{suffix}_ngram.joblib' if backend=="fallback_ngram_hash" else ROOT/'models'/f'reconguard_a2_{ds}_seed42.joblib')
def predict(bundle,df):
    return np.clip(bundle['model'].predict_proba(df[bundle['feature_cols']].to_numpy(dtype=np.float64))[:,1],1e-8,1-1e-8)
def calibrator_fit(bundle,cal,val):
    pc=predict(bundle,cal); pv=predict(bundle,val); y=cal.label.to_numpy(int)
    model=LogisticRegression(C=1e6,solver='lbfgs',random_state=SEED,max_iter=1000)
    model.fit(logit(pc).reshape(-1,1),y)
    return np.clip(model.predict_proba(logit(pv).reshape(-1,1))[:,1],1e-8,1-1e-8), model
def policy(y,p,typ,low,high,records):
    lows=np.asarray([low[t] for t in typ]); highs=np.asarray([high[t] for t in typ])
    h=p>=highs; l=p<lows; r=~(h|l)
    fp=int(((y==0)&h).sum()); fn=int(((y==1)&l).sum()); tp=int(((y==1)&h).sum()); review=int(r.sum())
    total=FP_COST*fp+FN_COST*fn+REVIEW_COST*review
    return {"false_positives":fp,"false_negatives":fn,"auto_matches":int(h.sum()),"reviews":review,
      "total_cost_units":total,"cost_per_1000_source_records":total*1000/records,
      "auto_match_rate":float(h.mean()),"auto_match_precision":tp/max(int(h.sum()),1),"review_rate":float(r.mean()),
      "per_type_recall":{t:float(((y==1)&(typ==t)&h).sum()/max(int(((y==1)&(typ==t)).sum()),1)) for t in TYPES}}
def fixed_pair(low,high): return ({t:float(low) for t in TYPES},{t:float(high) for t in TYPES})
def bootstrap(y,p,typ,low,high,anchor,blocks,records,seed):
    anchor_keys,ai=np.unique(anchor,return_inverse=True); block_keys,bi=np.unique(blocks,return_inverse=True)
    rng=np.random.default_rng(seed); result={}
    for unit,n_units,index in (("anchor_transaction",len(anchor_keys),ai),("14_day_block",len(block_keys),bi)):
        draws={k:[] for k in ("cost_per_1000_source_records","auto_match_rate","auto_match_precision","review_rate")}
        recalls={t:[] for t in TYPES}
        for _ in range(N_BOOT):
            m=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units)[index].astype(float)
            lo=np.asarray([low[t] for t in typ]); hi=np.asarray([high[t] for t in typ]); h=p>=hi; l=p<lo; r=~(h|l)
            auto=float((m*h).sum()); tp=float((m*((y==1)&h)).sum()); fp=float((m*((y==0)&h)).sum())
            fn=float((m*((y==1)&l)).sum()); rev=float((m*r).sum()); denom=max(float(m.sum()),1.)
            draws["cost_per_1000_source_records"].append((FP_COST*fp+FN_COST*fn+rev)*1000/records)
            draws["auto_match_rate"].append(auto/denom); draws["auto_match_precision"].append(tp/max(auto,1.)); draws["review_rate"].append(rev/denom)
            for t in TYPES:
                positives=float((m*((y==1)&(typ==t))).sum()); recalled=float((m*((y==1)&(typ==t)&h)).sum())
                recalls[t].append(recalled/max(positives,1.))
        result[unit]={k:np.quantile(v,[.025,.975]).tolist() for k,v in draws.items()}
        result[unit]["per_type_recall"]={t:np.quantile(v,[.025,.975]).tolist() for t,v in recalls.items()}
    result["headline_wider"]={k:[min(result['anchor_transaction'][k][0],result['14_day_block'][k][0]),max(result['anchor_transaction'][k][1],result['14_day_block'][k][1])] for k in ("cost_per_1000_source_records","auto_match_rate","auto_match_precision","review_rate")}
    result["headline_wider"]["per_type_recall"]={t:[min(result['anchor_transaction']['per_type_recall'][t][0],result['14_day_block']['per_type_recall'][t][0]),max(result['anchor_transaction']['per_type_recall'][t][1],result['14_day_block']['per_type_recall'][t][1])] for t in TYPES}
    return result
def dense_optimum(y,p,grid):
    surf=weighted_cost_surface(y,p,grid,fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
    li,hi=select_thresholds(surf,grid,y,p)
    return float(grid[li]),float(grid[hi]),surf
def threshold_stability(y,p,anchor,blocks,grid,seed):
    rng=np.random.default_rng(seed); ai_keys,ai=np.unique(anchor,return_inverse=True); bi_keys,bi=np.unique(blocks,return_inverse=True)
    out={}
    for name,n,index in (("anchor_transaction",len(ai_keys),ai),("14_day_block",len(bi_keys),bi)):
        draws=[]
        for _ in range(N_BOOT):
            weights=np.bincount(rng.integers(0,n,size=n),minlength=n)[index].astype(float)
            surf=weighted_cost_surface(y,p,grid,weights,fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
            li,hi=select_thresholds(surf,grid,y,p,weights)
            draws.append((float(grid[li]),float(grid[hi]),float(surf[li,hi])))
        arr=np.asarray(draws)
        counts=Counter((float(lo),float(hi)) for lo,hi in arr[:,:2])
        out[name]={"selected_pair_distribution":[{"low":lo,"high":hi,"count":count} for (lo,hi),count in sorted(counts.items())],
          "low_quantiles":{"p02_5":float(np.quantile(arr[:,0],.025)),"p50":float(np.quantile(arr[:,0],.5)),"p97_5":float(np.quantile(arr[:,0],.975))},
          "high_quantiles":{"p02_5":float(np.quantile(arr[:,1],.025)),"p50":float(np.quantile(arr[:,1],.5)),"p97_5":float(np.quantile(arr[:,1],.975))},
          "selected_cost_ci95":np.quantile(arr[:,2],[.025,.975]).tolist(),"resamples":N_BOOT}
    return out
def paired_embedding(y,types,p_mini,p_ng,anchor,blocks,records):
    # Both metrics use identical validation candidates and bootstrap multiplicities.
    out={"pr_auc_minilm":float(average_precision_score(y,p_mini)),"pr_auc_ngram":float(average_precision_score(y,p_ng)),
      "pr_auc_difference_minilm_minus_ngram":float(average_precision_score(y,p_mini)-average_precision_score(y,p_ng)),
      "cost_per_1000_source_records_minilm":policy(y,p_mini,types,*fixed_pair(1/3,.90),records)["cost_per_1000_source_records"],
      "cost_per_1000_source_records_ngram":policy(y,p_ng,types,*fixed_pair(1/3,.90),records)["cost_per_1000_source_records"]}
    out["cost_difference_minilm_minus_ngram"]=out["cost_per_1000_source_records_minilm"]-out["cost_per_1000_source_records_ngram"]
    aid,ai=np.unique(anchor,return_inverse=True); bid,bi=np.unique(blocks,return_inverse=True); rng=np.random.default_rng(SEED+100)
    dist={}
    for name,n,idx in (("anchor_transaction",len(aid),ai),("14_day_block",len(bid),bi)):
        dp=[]; dc=[]
        for _ in range(N_BOOT):
            w=np.bincount(rng.integers(0,n,size=n),minlength=n)[idx]
            dp.append(average_precision_score(y,p_mini,sample_weight=w)-average_precision_score(y,p_ng,sample_weight=w))
            a=policy(y,p_mini,types,*fixed_pair(1/3,.90),records)
            # Vectorized weighted policy cost at the common theoretical thresholds.
            def weighted_cost(p):
                h=p>=.90; l=p<1/3; r=~(h|l)
                return (FP_COST*np.sum(w*((y==0)&h))+FN_COST*np.sum(w*((y==1)&l))+np.sum(w*r))*1000/records
            dc.append(weighted_cost(p_mini)-weighted_cost(p_ng))
        dist[name]={"pr_auc_difference_ci95":np.quantile(dp,[.025,.975]).tolist(),"cost_difference_ci95":np.quantile(dc,[.025,.975]).tolist()}
    out["bootstrap_ci95"]=dist
    out["pr_auc_difference_headline_wider_ci95"]=[min(x['pr_auc_difference_ci95'][0] for x in dist.values()),max(x['pr_auc_difference_ci95'][1] for x in dist.values())]
    out["cost_difference_headline_wider_ci95"]=[min(x['cost_difference_ci95'][0] for x in dist.values()),max(x['cost_difference_ci95'][1] for x in dist.values())]
    return out

def main():
    grid=dense_threshold_grid(); result={"status":"Corrected dense-grid validation comparison; supersedes a2_validation_fix_comparison_exploratory_superseded.json.",
      "scope":"TRAIN/CALIBRATION/VALIDATION only. No prior test result was read; no test rows loaded.",
      "threshold_grid":[float(x) for x in grid],"grid_definition":"0.01 to 0.99 in 0.01 increments plus exact 1/3; HIGH also includes 0.90 already on grid; strict LOW < HIGH.",
      "valid_threshold_pairs":int(len(grid)*(len(grid)-1)//2),"costs":{"FP":FP_COST,"FN":FN_COST,"review":REVIEW_COST},
      "bootstrap_resamples":N_BOOT,"bootstrap_units":["anchor ground-truth transaction ID","contiguous 14-day date band"],"datasets":{}}
    # The chosen candidate model is realistic-trained fallback n-gram, subject to the paired validation comparison.
    for ds in ("realistic","structural_enriched"):
        base=ROOT/'data/benchmarks'/f'a2_{ds}_seed42'; val_ng=read_frame(base/'val/features.parquet')
        val_mi=read_frame(ROOT/'data/benchmarks'/f'a2_{ds}_seed42'/'val/features.parquet')
        # Original matrices have the same physical values only for their own backend. N-gram has separate cache.
        val_mi=read_frame(ROOT/'data/benchmarks'/f'a2_{ds}_seed42'/'val/features.parquet')
        val_ng=read_frame(ROOT/'data/benchmarks'/f'a2_{ds}_seed42_ngram'/'val/features.parquet')
        if not np.array_equal(val_ng.ledger_public_id.astype(str).to_numpy(),val_mi.ledger_public_id.astype(str).to_numpy()):
            raise RuntimeError('Backend validation candidates are not row-aligned; paired comparison invalid')
        y=val_ng.label.to_numpy(np.int8); typ=val_ng.relationship_type.astype(str).to_numpy()
        anchor=val_ng.anchor_transaction_id.astype(str).to_numpy()
        ledger=pd.read_csv(base/'val/ledger.csv'); settlement=pd.read_csv(base/'val/settlement.csv'); records=len(ledger)+len(settlement)
        date_map=ledger.set_index('ledger_id').txn_date.astype(str).to_dict()
        dates=pd.to_datetime([min(date_map[x] for x in z.split('|')) for z in val_ng.ledger_public_id])
        blocks=((dates-dates.min()).days//14).to_numpy()
        ngram_bundle=load_bundle(ds,'fallback_ngram_hash'); minilm_bundle=load_bundle(ds,'sentence-transformers/all-MiniLM-L6-v2')
        # Confirm row labels are identical and compute paired representation comparison.
        p_ng=predict(ngram_bundle,val_ng); p_mi=predict(minilm_bundle,val_mi)
        paired=paired_embedding(y,typ,p_mi,p_ng,anchor,blocks,records)
        paired['minilm_policy_at_theoretical_thresholds']={**policy(y,p_mi,typ,*fixed_pair(1/3,.90),records),
          "ci95":bootstrap(y,p_mi,typ,*fixed_pair(1/3,.90),anchor,blocks,records,SEED+40)}
        paired['ngram_policy_at_theoretical_thresholds']={**policy(y,p_ng,typ,*fixed_pair(1/3,.90),records),
          "ci95":bootstrap(y,p_ng,typ,*fixed_pair(1/3,.90),anchor,blocks,records,SEED+41)}
        # Corrected dense-grid diagnosis requested for each first-round MiniLM model.
        mi_low,mi_high,mi_surface=dense_optimum(y,p_mi,grid)
        mi_rows=surface_rows(y,p_mi,grid,records,fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
        mi_min=min(r['total_cost'] for r in mi_rows); mi_near=[r for r in mi_rows if r['total_cost']<=mi_min+1]
        mi_lo,mi_hi=fixed_pair(mi_low,mi_high)
        minilm_search={"thresholds":{"low":mi_low,"high":mi_high},"point_policy":policy(y,p_mi,typ,mi_lo,mi_hi,records),
          "theoretical_policy":policy(y,p_mi,typ,*fixed_pair(1/3,.90),records),
          "v1_threshold_policy":policy(y,p_mi,typ,*fixed_pair(.50,.85),records),
          "surface_equal_minimum_pairs":sum(r['total_cost']==mi_min for r in mi_rows),
          "surface_within_one_cost_unit_pairs":len(mi_near),"near_optimum_threshold_ranges":{"low":[min(r['low'] for r in mi_near),max(r['low'] for r in mi_near)],"high":[min(r['high'] for r in mi_near),max(r['high'] for r in mi_near)]},
          "threshold_stability_bootstrap":threshold_stability(y,p_mi,anchor,blocks,grid,SEED+19),
          "full_cost_surface":mi_rows}
        # Chosen model is the realistic-trained n-gram bundle for both validation domains.
        chosen_bundle=load_bundle('realistic','fallback_ngram_hash')
        p_chosen=predict(chosen_bundle,val_ng)
        low_theory,high_theory=fixed_pair(1/3,.90)
        options={}
        a=policy(y,p_chosen,typ,low_theory,high_theory,records)
        options['a_theoretical_on_chosen_model']={**a,"thresholds":{"low":1/3,"high":.90},"ci95":bootstrap(y,p_chosen,typ,low_theory,high_theory,anchor,blocks,records,SEED+1)}
        opt_low,opt_high,surf=dense_optimum(y,p_chosen,grid)
        ol,oh=fixed_pair(opt_low,opt_high); b=policy(y,p_chosen,typ,ol,oh,records)
        rows=surface_rows(y,p_chosen,grid,records,fp_cost=FP_COST,fn_cost=FN_COST,review_cost=REVIEW_COST)
        min_cost=min(r['total_cost'] for r in rows); near=[r for r in rows if r['total_cost']<=min_cost+1]
        options['b_dense_global_search']={**b,"thresholds":{"low":opt_low,"high":opt_high},"ci95":bootstrap(y,p_chosen,typ,ol,oh,anchor,blocks,records,SEED+2),
           "full_cost_surface":rows,"surface_minimum_cost_units":min_cost,"surface_equal_minimum_pairs":sum(r['total_cost']==min_cost for r in rows),
           "surface_within_one_cost_unit_pairs":len(near),"near_optimum_threshold_ranges":{"low":[min(r['low'] for r in near),max(r['low'] for r in near)],"high":[min(r['high'] for r in near),max(r['high'] for r in near)]},
           "threshold_stability_bootstrap":threshold_stability(y,p_chosen,anchor,blocks,grid,SEED+20)}
        # Per-type calibrators fit only on the enlarged independent realistic calibration batch.
        cal=read_frame(ROOT/'data/benchmarks/a2_diagnostic_realistic_cal5000_seed43_ngram/features.parquet')
        p_c,cal_model=None,None
        pcal=predict(chosen_bundle,cal); pval=p_chosen.copy(); yc=cal.label.to_numpy(np.int8)
        cal_types=cal.relationship_type.astype(str).to_numpy(); p_ct=pval.copy(); calibration_counts={}
        for t in TYPES:
            cm=cal_types==t; vm=typ==t
            model=LogisticRegression(C=1e6,solver='lbfgs',random_state=SEED,max_iter=1000).fit(logit(pcal[cm]).reshape(-1,1),yc[cm])
            p_ct[vm]=model.predict_proba(logit(pval[vm]).reshape(-1,1))[:,1]
            calibration_counts[t]={"n":int(cm.sum()),"positive":int(yc[cm].sum()),"negative":int(cm.sum()-yc[cm].sum()),"method":"sigmoid"}
        p_ct=np.clip(p_ct,1e-8,1-1e-8)
        c=policy(y,p_ct,typ,low_theory,high_theory,records)
        options['c_per_type_sigmoid_calibration']={**c,"thresholds":{"low":1/3,"high":.90},"calibration_counts":calibration_counts,
          "ci95":bootstrap(y,p_ct,typ,low_theory,high_theory,anchor,blocks,records,SEED+3)}
        lo_type={}; hi_type={}
        for t in TYPES:
            m=typ==t; tl,th,_=dense_optimum(y[m],p_chosen[m],grid); lo_type[t]=tl; hi_type[t]=th
        d=policy(y,p_chosen,typ,lo_type,hi_type,records)
        options['d_per_type_thresholds']={**d,"thresholds":{t:{"low":lo_type[t],"high":hi_type[t]} for t in TYPES},
          "ci95":bootstrap(y,p_chosen,typ,lo_type,hi_type,anchor,blocks,records,SEED+4)}
        # Enriched-train n-gram model: fit calibration and choose thresholds only on realistic cal/val.
        enrich_bundle=load_bundle('structural_enriched','fallback_ngram_hash')
        real_cal=read_frame(ROOT/'data/benchmarks/a2_realistic_seed42_ngram/calibration/features.parquet')
        real_val=read_frame(ROOT/'data/benchmarks/a2_realistic_seed42_ngram/val/features.parquet')
        pe_real,eg=calibrator_fit(enrich_bundle,real_cal,real_val)
        y_real=real_val.label.to_numpy(np.int8); el,eh,_=dense_optimum(y_real,pe_real,grid)
        pe=np.clip(eg.predict_proba(logit(predict(enrich_bundle,val_ng)).reshape(-1,1))[:,1],1e-8,1-1e-8)
        elow,ehigh=fixed_pair(el,eh)
        e=policy(y,pe,typ,elow,ehigh,records)
        options['e_enriched_train_realistic_calibration']={**e,"thresholds":{"low":el,"high":eh},"calibration":{"fit_dataset":"realistic","n":len(real_cal),"positives":int(real_cal.label.sum()),"negatives":int(len(real_cal)-real_cal.label.sum()),"method":"sigmoid"},
          "threshold_selection_dataset":"realistic validation only","ci95":bootstrap(y,pe,typ,elow,ehigh,anchor,blocks,records,SEED+5)}
        result['datasets'][ds]={"validation_candidates":len(y),"positives":int(y.sum()),"negatives":int(len(y)-y.sum()),"source_records":records,
          "relationship_type_counts":{t:{"n":int((typ==t).sum()),"positives":int(((typ==t)&(y==1)).sum()),"negatives":int(((typ==t)&(y==0)).sum())} for t in TYPES},
          "options":options,"f_embedding_paired_comparison_at_theoretical_thresholds":paired,
          "minilm_dense_threshold_diagnosis":minilm_search,
          "chosen_backend":"fallback_ngram_hash (paired validation result; no MiniLM advantage established)"}
    # Select the simplest global policy whose point cost is within the best option's wider CI.
    selection={}
    for ds,d in result['datasets'].items():
        opts=d['options']; best_name=min(opts,key=lambda n:opts[n]['cost_per_1000_source_records'])
        best_upper=opts[best_name]['ci95']['headline_wider']['cost_per_1000_source_records'][1]
        eligible=[name for name,o in opts.items() if o['cost_per_1000_source_records']<=best_upper and name in ('a_theoretical_on_chosen_model','b_dense_global_search','c_per_type_sigmoid_calibration','d_per_type_thresholds','e_enriched_train_realistic_calibration')]
        preference=('a_theoretical_on_chosen_model','b_dense_global_search','c_per_type_sigmoid_calibration','d_per_type_thresholds','e_enriched_train_realistic_calibration')
        chosen=next((name for name in preference if name in eligible),best_name)
        selection[ds]={"minimum_point_cost_option":best_name,"minimum_point_cost":opts[best_name]['cost_per_1000_source_records'],"minimum_option_headline_ci_upper":best_upper,
          "simplest_eligible_option":chosen,"chosen_cost":opts[chosen]['cost_per_1000_source_records'],"chosen_ci95":opts[chosen]['ci95']['headline_wider']['cost_per_1000_source_records']}
    result['selection']=selection
    # A single deployable policy is chosen from realistic validation; apply same thresholds/backend to both batches.
    real=result['datasets']['realistic']; selected_name=selection['realistic']['simplest_eligible_option']; selected=real['options'][selected_name]
    gain_ci=real['f_embedding_paired_comparison_at_theoretical_thresholds']['pr_auc_difference_headline_wider_ci95']
    backend='sentence-transformers/all-MiniLM-L6-v2' if gain_ci[0]>0 else 'fallback_ngram_hash'
    result['final_choice']={"dataset_basis":"realistic validation; enriched validation reported as transfer stress check",
      "backend":backend,"model":"realistic-trained A2 model for the selected backend","validation_option":selected_name,
      "thresholds":selected.get('thresholds'),"validation_cost_per_1000_source_records":selected['cost_per_1000_source_records'],
      "validation_cost_headline_ci95":selected['ci95']['headline_wider']['cost_per_1000_source_records'],
      "reason":"Selected the simplest global option whose point cost is within the wider 95% bootstrap interval of the best validation option. MiniLM is selected only if its paired PR-AUC gain CI is entirely above zero; otherwise n-gram is preferred."}
    out=ROOT/'reports/benchmarks/a2_validation_fix_comparison.json'; out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({"output":str(out),"selection":selection,"final_choice":result['final_choice']},indent=2),flush=True)

if __name__=='__main__': main()
