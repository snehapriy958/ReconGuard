"""Add uncertainty to the frozen Phase 4 labeled-pool test result."""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
frame = pd.read_parquet(ROOT / "data/processed/unified_labeled_candidates.parquet")
test = frame[frame.split == "test"].reset_index(drop=True)
bundle = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")
x = test[bundle["feature_cols"]].to_numpy(dtype=np.float64)
y = test.label.to_numpy(np.int8)
p = bundle["calibrator"].predict_proba(x)[:, 1]
ledger_truth = pd.read_csv(ROOT / "data/raw/_hidden_ledger_truth.csv").set_index("ledger_id")
anchor = np.asarray([str(ledger_truth.loc[x.split("|")[0], "_gt_txn_id"])
                     for x in test.ledger_public_id])
unique_anchor, inverse = np.unique(anchor, return_inverse=True)
ledger = pd.read_csv(ROOT / "data/raw/ledger.csv").set_index("ledger_id")
dates = pd.to_datetime([ledger.loc[x.split("|")[0], "txn_date"] for x in test.ledger_public_id])
block_key = ((dates - dates.min()).days // 14).to_numpy()
unique_blocks, block_inverse = np.unique(block_key, return_inverse=True)
high, low = float(bundle["threshold_policy"]["high_threshold"]), float(bundle["threshold_policy"]["low_threshold"])

def score(weights):
    pred = p >= 0.5
    tp = float(weights[pred & (y == 1)].sum()); fp = float(weights[pred & (y == 0)].sum())
    fn = float(weights[(~pred) & (y == 1)].sum())
    precision = tp / max(tp + fp, 1e-12); recall = tp / max(tp + fn, 1e-12)
    f1 = 2 * precision * recall / max(precision + recall, 1e-12)
    brier = float(np.average((p-y)**2, weights=weights))
    ece = 0.0
    for lo, hi in zip(np.linspace(0,1,16)[:-1], np.linspace(0,1,16)[1:]):
        mask = (p >= lo) & ((p < hi) if hi < 1 else (p <= hi))
        mass = weights[mask].sum()
        if mass:
            ece += mass / weights.sum() * abs(np.average(p[mask],weights=weights[mask]) - np.average(y[mask],weights=weights[mask]))
    return {"precision":precision,"recall":recall,"f1":f1,
            "roc_auc":float(roc_auc_score(y,p,sample_weight=weights)),
            "pr_auc":float(average_precision_score(y,p,sample_weight=weights)),"brier":brier,"ece":float(ece)}

point = score(np.ones(len(y)))
draws = {method:{key:[] for key in point} for method in ("anchor","date_block")}
rng = np.random.default_rng(42042)
for _ in range(1000):
    a = np.bincount(rng.integers(0,len(unique_anchor),size=len(unique_anchor)), minlength=len(unique_anchor))
    b = np.bincount(rng.integers(0,len(unique_blocks),size=len(unique_blocks)), minlength=len(unique_blocks))
    for method, weights in (("anchor",a[inverse].astype(float)),("date_block",b[block_inverse].astype(float))):
        if weights.sum() == 0: weights = np.ones(len(y))
        values = score(weights)
        for key in point: draws[method][key].append(values[key])
result = {}
for key, value in point.items():
    a = np.quantile(draws["anchor"][key],[.025,.975]).tolist()
    b = np.quantile(draws["date_block"][key],[.025,.975]).tolist()
    result[key] = {"value":value,"anchor_transaction_ci95":a,"date_block_ci95":b,
        "headline_ci95":[min(a[0],b[0]),max(a[1],b[1])],"n":len(y),"bootstrap_resamples":1000}
out = {"label":"v1 (labeled pool, class-imbalanced)","source":"reports/phase4/final_held_out_test_evaluation.json",
    "n":len(y),"positives":int(y.sum()),"negatives":int(len(y)-y.sum()),"thresholds":{"high":high,"low":low},
    "metric_threshold":0.5,
    "metrics":result,"bootstrap_units":{"anchor":"ledger-side ground-truth transaction ID",
        "date_block":"contiguous 14-day date bands","date_block_count":len(unique_blocks)},
    "auto_match":{"n":int((p>=high).sum()),"false_positives":int(((p>=high)&(y==0)).sum()),
        "true_positives":int(((p>=high)&(y==1)).sum()),
        "exact_precision_lower_95_one_sided":float(__import__("scipy.stats",fromlist=["beta"]).beta.ppf(.05,int(((p>=high)&(y==1)).sum()),int(((p>=high)&(y==0)).sum())+1))}}
(ROOT / "reports/benchmarks/legacy_v1_labeled_pool.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
print(json.dumps({"report":"reports/benchmarks/legacy_v1_labeled_pool.json","n":len(y),"metrics":point}))
