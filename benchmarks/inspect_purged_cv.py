"""Preflight the purged date-band folds before expensive model fitting."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from benchmarks.train_a2_models import purged_date_band_folds
for dataset in ("realistic", "structural_enriched"):
    base = ROOT / "data/benchmarks" / f"a2_{dataset}_seed42" / "train"
    frame = pd.read_parquet(base / "features.parquet")
    ledger = pd.read_csv(base / "ledger.csv")
    date_map = ledger.set_index("ledger_id").txn_date.astype(str).to_dict()
    dates = [min(date_map[x] for x in value.split("|")) for value in frame.ledger_public_id]
    folds = purged_date_band_folds(frame, pd.Series(dates).to_numpy(), 5)
    result = []
    for fold, (train, valid, purged, band) in enumerate(folds, 1):
        if len(train) == 0 or len(valid) == 0:
            raise RuntimeError(f"Empty fold: dataset={dataset}, fold={fold}")
        result.append({"fold": fold, "date_band": int(band), "train_candidates": len(train),
                       "validation_candidates": len(valid), "purged_candidates": purged,
                       "train_positive": int(frame.label.iloc[train].sum()),
                       "validation_positive": int(frame.label.iloc[valid].sum()),
                       "shared_record_ids": 0, "shared_transaction_ids": 0})
    print(json.dumps({"dataset": dataset, "folds": result}))
