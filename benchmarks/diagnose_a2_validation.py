"""Validation-only A2 threshold diagnosis; never reads test data or test reports."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_score, recall_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.calibrate_a2_thresholds import ece, threshold_grid

TYPES = ("one_to_one", "one_to_many", "many_to_one")
FP, FN, REVIEW = 10, 3, 1


def load(dataset: str):
    base = ROOT / "data/benchmarks" / f"a2_{dataset}_seed42"
    bundle = joblib.load(ROOT / "models" / f"reconguard_a2_{dataset}_seed42.joblib")
    val = pd.read_parquet(base / "val/features.parquet")
    train = pd.read_parquet(base / "train/features.parquet")
    p = bundle["model"].predict_proba(val[bundle["feature_cols"]].to_numpy(dtype=np.float64))[:, 1]
    return base, bundle, train, val, np.clip(p, 1e-8, 1-1e-8)


def cost(y, p, lo, hi):
    high, low = p >= hi, p < lo
    rev = ~(high | low)
    fp = int(((y == 0) & high).sum())
    fn = int(((y == 1) & low).sum())
    reviews = int(rev.sum())
    total = FP * fp + FN * fn + REVIEW * reviews
    return {"fp": fp, "fn": fn, "review": reviews, "total_cost": total,
            "cost_per_1000_candidates": total / len(y) * 1000,
            "auto_match_rate": float(high.mean()),
            "review_rate": float(rev.mean()),
            "auto_match_precision": float(((y == 1) & high).sum() / max(high.sum(), 1))}


def main():
    result = {"provenance": "Validation-only diagnosis. No test rows or test reports loaded.",
              "objective": "minimize total cost; FP=10, FN=3, review=1; ties minimize reviews, then prefer higher HIGH, then lower LOW.",
              "grid": "0, 20 probability quantiles, 1; unique values; all ordered pairs LOW<=HIGH.", "datasets": {}}
    for ds in ("realistic", "structural_enriched"):
        base, bundle, train, val, p = load(ds)
        y = val.label.to_numpy(np.int8)
        grid = threshold_grid(p)
        source_records = (len(pd.read_csv(base / "val/ledger.csv")) +
                          len(pd.read_csv(base / "val/settlement.csv")))
        def with_record_cost(row):
            if "total_cost" in row:
                row["cost_per_1000_source_records"] = row["total_cost"] * 1000 / source_records
            return row
        candidates = []
        for lo in grid:
            for hi in grid[grid >= lo]:
                candidates.append({"low": float(lo), "high": float(hi), **cost(y, p, lo, hi)})
        best = min(candidates, key=lambda x: (x["total_cost"], x["review"], -x["high"], x["low"]))
        by_type = {}
        for typ in TYPES:
            m = val.relationship_type.astype(str).to_numpy() == typ
            yt, pt = y[m], p[m]
            rel, _ = ece(yt, pt)
            thresholds = {}
            for t in (.50, .85, .90):
                pred = pt >= t
                thresholds[str(t)] = {"precision": float(precision_score(yt, pred, zero_division=0)),
                                      "recall": float(recall_score(yt, pred, zero_division=0)),
                                      "tp": int(((yt == 1) & pred).sum()), "fp": int(((yt == 0) & pred).sum())}
            by_type[typ] = {"n": int(m.sum()), "positives": int(yt.sum()), "negatives": int((yt == 0).sum()),
                "training_positives": int(((train.relationship_type.astype(str).to_numpy() == typ) &
                                           (train.label.to_numpy() == 1)).sum()),
                "roc_auc": float(roc_auc_score(yt, pt)) if len(np.unique(yt)) > 1 else None,
                "pr_auc": float(average_precision_score(yt, pt)), "ece_15_bins": rel,
                "reliability_15_bins": ece(yt, pt)[1], "at_threshold": thresholds}
        group_size = val.group_size.astype(int)
        fp_rows = []
        for i in np.flatnonzero((y == 0) & (p > .50)):
            fp_rows.append({"relationship_type": str(val.iloc[i].relationship_type),
                            "probability": float(p[i]), "group_size": int(group_size.iloc[i]),
                            "ledger_ids": str(val.iloc[i].ledger_public_id),
                            "settlement_ids": str(val.iloc[i].settlement_public_id)})
        high_curve = []
        for hi in grid:
            high_curve.append(with_record_cost({"high": float(hi), **cost(y, p, best["low"], hi)}) if hi >= best["low"] else
                              {"high": float(hi), "invalid_below_selected_low": True})
        low_curve = []
        for lo in grid:
            low_curve.append(with_record_cost({"low": float(lo), **cost(y, p, lo, best["high"])}) if lo <= best["high"] else
                             {"low": float(lo), "invalid_above_selected_high": True})
        fixed = {f"high={hi},low={lo}": with_record_cost(cost(y, p, lo, hi))
                 for hi, lo in ((best["high"], best["low"]), (.90, 1/3), (.85, .50))}
        minimum = best["total_cost"]
        plateau = [x for x in candidates if x["total_cost"] == minimum]
        result["datasets"][ds] = {"validation_n": len(y), "source_records": source_records, "positives": int(y.sum()), "negatives": int(len(y)-y.sum()),
            "selected_thresholds": {"low": best["low"], "high": best["high"], **with_record_cost({k:v for k,v in best.items() if k not in ("low","high")})},
            "selected_grid_count": int(len(grid)), "searched_pair_count": len(candidates),
            "cost_curve_at_selected_other_threshold": {"vary_high": high_curve, "vary_low": low_curve},
            "fixed_threshold_costs": fixed, "equal_minimum_cost_pairs": len(plateau),
            "minimum_cost_pair_ranges": {"low": [min(x["low"] for x in plateau), max(x["low"] for x in plateau)],
                                         "high": [min(x["high"] for x in plateau), max(x["high"] for x in plateau)]},
            "false_positive_rows_probability_above_0_50": fp_rows, "false_positive_count_above_0_50": len(fp_rows),
            "by_relationship_type": by_type}
    out = ROOT / "reports/benchmarks/a2_threshold_diagnostics_validation.json"
    out.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"report": str(out), "datasets": {k:{"thresholds":v["selected_thresholds"],
        "fp_above_050":v["false_positive_count_above_0_50"], "minimum_plateau_pairs":v["equal_minimum_cost_pairs"]}
        for k,v in result["datasets"].items()}}, indent=2), flush=True)


if __name__ == "__main__":
    main()
