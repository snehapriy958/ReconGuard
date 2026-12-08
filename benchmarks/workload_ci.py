"""Cluster-bootstrap workload rates on the same source-record sample."""
from __future__ import annotations

import numpy as np


def ci_containing_point(point: float, draws, confidence: float = 0.95):
    """Use percentile CI when centered; otherwise fall back to a centered error CI.

    Unique-record workload is a nonlinear set union. Its ordinary percentile
    bootstrap can be biased away from the finite-batch point estimate. The
    fallback is a conservative symmetric interval from the 95th percentile of
    absolute centered bootstrap errors and necessarily contains the point.
    """
    values=np.asarray(draws,dtype=float)
    if values.size==0: raise ValueError('bootstrap draws must not be empty')
    alpha=(1-confidence)/2
    percentile=np.quantile(values,[alpha,1-alpha]).astype(float).tolist()
    if percentile[0] <= point <= percentile[1]:
        interval=percentile; method='percentile'
    else:
        center=float(np.mean(values))
        radius=float(np.quantile(np.abs(values-center),confidence))
        interval=[float(point-radius),float(point+radius)]
        method='centered_absolute_error_fallback'
    assert interval[0] <= point <= interval[1], (point,interval)
    return {'interval':interval,'method':method,'point_estimate':float(point),
            'bootstrap_center':float(np.mean(values)),'resamples':int(values.size)}


def incidence(frame, record_ids):
    """Flatten candidate record membership; every source record is retained."""
    record_lookup={str(value):i for i,value in enumerate(record_ids)}
    rec_idx=[]; candidate_idx=[]
    for i,row in enumerate(frame.itertuples()):
        ids=set(str(row.ledger_public_id).split('|')) | set(str(row.settlement_public_id).split('|'))
        for record_id in ids:
            if record_id not in record_lookup:
                raise ValueError(f'candidate references unknown source record: {record_id}')
            rec_idx.append(record_lookup[record_id]); candidate_idx.append(i)
    return np.asarray(rec_idx,dtype=np.int32),np.asarray(candidate_idx,dtype=np.int32)


def bootstrap_workloads(frame, system_decisions, labels, source_record_ids,
                        anchor_record_unit_members, anchor_candidate_unit_labels,
                        date_record_unit_labels,
                        date_candidate_unit_labels, point_rates, resamples=1000,
                        seed=42):
    """Return paired system rates/differences from shared anchor/date resamples.

    ``record_unit_members`` and ``candidate_unit_labels`` define the anchor-ID
    cluster bootstrap. The corresponding ``date_*`` inputs define contiguous
    14-day blocks. Each replicate draws units once and applies the same draw to
    all systems. The denominator is the unique source-record sample in that
    replicate, rather than the full, unsampled batch.
    """
    y=np.asarray(labels,dtype=np.int8); rec_idx,cand_idx=incidence(frame,source_record_ids)
    systems=list(system_decisions); chosen='chosen_a2'
    if chosen not in system_decisions: raise ValueError('chosen_a2 is required for paired workload comparisons')
    plans=(('anchor_transaction',anchor_record_unit_members,anchor_candidate_unit_labels),
           ('14_day_block',date_record_unit_labels,date_candidate_unit_labels))
    per_system={s:{} for s in systems}; paired={s:{} for s in systems if s!=chosen}
    reductions={s:{} for s in systems if s!=chosen}; relative_reductions={s:{} for s in systems if s!=chosen}
    point_diffs={s:point_rates[chosen]-point_rates[s] for s in systems if s!=chosen}
    for unit_name,record_members,candidate_labels in plans:
        unit_values=sorted({str(u) for row in record_members for u in row} | {str(u) for u in candidate_labels})
        unit_to_idx={u:i for i,u in enumerate(unit_values)}; n_units=len(unit_values)
        rm_idx=[]; rm_rec=[]
        for ri,members in enumerate(record_members):
            for member in set(str(x) for x in members):
                rm_idx.append(unit_to_idx[member]); rm_rec.append(ri)
        rm_idx=np.asarray(rm_idx,dtype=np.int32); rm_rec=np.asarray(rm_rec,dtype=np.int32)
        c_unit_idx=np.asarray([unit_to_idx[str(u)] for u in candidate_labels],dtype=np.int32)
        system_draws={s:[] for s in systems}; diff_draws={s:[] for s in systems if s!=chosen}
        rng=np.random.default_rng(seed+(0 if unit_name=='anchor_transaction' else 10_000))
        for _ in range(resamples):
            mult=np.bincount(rng.integers(0,n_units,size=n_units),minlength=n_units)
            included_candidates=mult[c_unit_idx]>0
            included_records=np.zeros(len(source_record_ids),dtype=bool)
            np.logical_or.at(included_records,rm_rec,mult[rm_idx]>0)
            denominator=int(included_records.sum())
            if denominator==0: continue
            rates={}
            for name,(high,review) in system_decisions.items():
                high=np.asarray(high,dtype=bool); review=np.asarray(review,dtype=bool)
                pending_candidate=(review | ((y==1)&~high&~review)) & included_candidates
                high_candidate=high & included_candidates
                pending=np.zeros(len(source_record_ids),dtype=bool); resolved=np.zeros_like(pending)
                np.logical_or.at(pending,rec_idx,pending_candidate[cand_idx])
                np.logical_or.at(resolved,rec_idx,high_candidate[cand_idx])
                rate=float(np.count_nonzero(included_records & pending & ~resolved)/denominator)
                rates[name]=rate; system_draws[name].append(rate)
            for name in diff_draws: diff_draws[name].append(rates[chosen]-rates[name])
        for name in systems:
            summary=ci_containing_point(point_rates[name],system_draws[name])
            per_system[name][unit_name]=summary
        for name,draws in diff_draws.items():
            summary=ci_containing_point(point_diffs[name],draws)
            paired[name][unit_name]=summary
            reduction_point=-point_diffs[name]
            reductions[name][unit_name]=ci_containing_point(reduction_point,[-v for v in draws])
            base_draws=system_draws[name]; a2_draws=system_draws[chosen]
            relative_draws=[(b-a)/b for b,a in zip(base_draws,a2_draws) if b>0]
            relative_point=(point_rates[name]-point_rates[chosen])/point_rates[name] if point_rates[name]>0 else 0.0
            relative_reductions[name][unit_name]=ci_containing_point(relative_point,relative_draws or [relative_point])
    for name in systems:
        a=per_system[name]['anchor_transaction']['interval']; b=per_system[name]['14_day_block']['interval']
        per_system[name]['headline_wider']=[min(a[0],b[0]),max(a[1],b[1])]
    return {'system_rate_ci95':per_system,'a2_minus_baseline_difference_ci95':paired,
            'baseline_minus_a2_absolute_reduction_ci95':reductions,
            'baseline_minus_a2_relative_reduction_ci95':relative_reductions,
            'paired_resampling':True,'point_differences_a2_minus_baseline':point_diffs}
