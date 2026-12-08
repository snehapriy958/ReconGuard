import numpy as np
import pandas as pd

from benchmarks.workload_ci import bootstrap_workloads, ci_containing_point


def test_workload_bootstrap_uses_paired_resamples_and_point_containing_intervals():
    frame=pd.DataFrame({
        'ledger_public_id':['L0','L0','L1'],
        'settlement_public_id':['S0','S1','S1'],
    })
    labels=np.asarray([1,0,1],dtype=np.int8)
    decisions={
        'chosen_a2':(np.asarray([True,False,True]),np.asarray([False,True,False])),
        'rule_v1':(np.asarray([True,True,False]),np.asarray([False,False,True])),
    }
    points={'chosen_a2':0.25,'rule_v1':0.5}
    result=bootstrap_workloads(
        frame,decisions,labels,['L0','L1','S0','S1'],
        [['GT0'],['GT1'],['GT0'],['GT1']],['GT0','GT0','GT1'],
        ['D0','D0','D1','D1'],['D0','D0','D1'],points,resamples=300,seed=17,
    )
    assert result['paired_resampling'] is True
    assert result['point_differences_a2_minus_baseline']['rule_v1']==-0.25
    for systems in result['system_rate_ci95'].values():
        point=systems['anchor_transaction']['point_estimate']
        for unit,interval in systems.items():
            if unit=='headline_wider':
                assert interval[0] <= point <= interval[1]
            else:
                assert interval['interval'][0] <= interval['point_estimate'] <= interval['interval'][1]
    for units in result['a2_minus_baseline_difference_ci95'].values():
        for interval in units.values():
            assert interval['interval'][0] <= interval['point_estimate'] <= interval['interval'][1]


def test_biased_percentile_workload_interval_uses_point_centered_fallback():
    result=ci_containing_point(0.30,np.asarray([0.18,0.20,0.22,0.24,0.25]*20))
    assert result['method']=='centered_absolute_error_fallback'
    assert result['interval'][0] <= 0.30 <= result['interval'][1]
