import numpy as np
import pandas as pd

from benchmarks.compare_baselines_b2 import v2_decisions


def test_rule_v2_keeps_exact_structural_matches_and_only_fuzzy_matches_one_to_one():
    frame=pd.DataFrame({
        'relationship_type':['one_to_one','one_to_one','many_to_one','many_to_one'],
        'relative_amount_diff':[0.001,0.05,0.0,0.0],
        'date_diff_days':[0,0,0,0],
    })
    params={'relative_amount_tolerance':0.01,'date_window_days':1,
            'rapidfuzz_token_set_ratio_min':0.8}
    high,review=v2_decisions(frame,np.asarray([0.95,0.95,0.99,0.99]),params,
                            np.asarray([False,False,False,True]))
    assert high.tolist()==[True,False,False,True]
    assert review.tolist()==[False,True,False,False]
