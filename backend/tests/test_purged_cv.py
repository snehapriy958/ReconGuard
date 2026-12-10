import json

import numpy as np
import pandas as pd

from benchmarks.train_a2_models import purged_date_band_folds


def test_purged_date_band_folds_have_no_shared_records_or_transactions():
    frame = pd.DataFrame({
        "ledger_public_id": ["L1", "L2", "L3", "L4", "L5", "L6"],
        "settlement_public_id": ["S1", "S2", "S3", "S4", "S5", "S6"],
        "ground_truth_transaction_ids": [json.dumps([f"t{i}"]) for i in range(1, 7)],
    })
    dates = pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-05", "2024-01-07", "2024-01-09", "2024-01-11"])
    for train, valid, _purged, _band in purged_date_band_folds(frame, dates.to_numpy(), 5):
        records_train = {rid for i in train for rid in
                         (frame.iloc[i].ledger_public_id, frame.iloc[i].settlement_public_id)}
        records_valid = {rid for i in valid for rid in
                         (frame.iloc[i].ledger_public_id, frame.iloc[i].settlement_public_id)}
        tx_train = {tx for i in train for tx in json.loads(frame.iloc[i].ground_truth_transaction_ids)}
        tx_valid = {tx for i in valid for tx in json.loads(frame.iloc[i].ground_truth_transaction_ids)}
        assert records_train.isdisjoint(records_valid)
        assert tx_train.isdisjoint(tx_valid)


def test_purge_drops_candidate_sharing_transaction_or_record():
    frame = pd.DataFrame({
        "ledger_public_id": ["L1", "L2", "L1", "L4", "L5", "L6"],
        "settlement_public_id": ["S1", "S2", "S3", "S4", "S5", "S6"],
        "ground_truth_transaction_ids": ['["tx_shared"]', '["t2"]', '["t3"]',
                                         '["t4"]', '["tx_shared"]', '["t6"]'],
    })
    # Candidate 2 will be held out in its date band; the repeated ledger ID
    # candidate must be absent from that fold's training set.
    dates = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06"])
    folds = purged_date_band_folds(frame, dates.to_numpy(), 5)
    assert any(purged > 0 for _train, _valid, purged, _band in folds)
    for train, valid, _purged, _band in folds:
        records_train = {rid for i in train for rid in (frame.iloc[i].ledger_public_id,
                                                        frame.iloc[i].settlement_public_id)}
        records_valid = {rid for i in valid for rid in (frame.iloc[i].ledger_public_id,
                                                        frame.iloc[i].settlement_public_id)}
        tx_train = {tx for i in train for tx in json.loads(frame.iloc[i].ground_truth_transaction_ids)}
        tx_valid = {tx for i in valid for tx in json.loads(frame.iloc[i].ground_truth_transaction_ids)}
        assert records_train.isdisjoint(records_valid)
        assert tx_train.isdisjoint(tx_valid)
