import pandas as pd

from ml.data_generation.generate import generate


def test_ground_truth_transaction_never_crosses_splits(tmp_path):
    generate(120, 73, tmp_path, noise_level=0.8, structural_share=0.9)
    ledger = pd.read_csv(tmp_path / "_hidden_ledger_truth.csv")
    settlement = pd.read_csv(tmp_path / "_hidden_settlement_truth.csv")
    assignments = pd.concat([
        ledger[['_gt_txn_id', '_split']], settlement[['_gt_txn_id', '_split']]
    ]).drop_duplicates()

    assert set(assignments['_split']) == {'train', 'calibration', 'val', 'test'}
    assert not assignments['_gt_txn_id'].duplicated().any()

