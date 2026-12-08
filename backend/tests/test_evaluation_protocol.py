import pandas as pd
import pytest
from pathlib import Path

from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.candidate_generation.blocking_v2_reference import generate_structural_candidates as generate_structural_candidates_reference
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


def _candidate_group_set(candidates):
    return {(tuple(sorted(c.ledger_ids)), tuple(sorted(c.settlement_ids))) for c in candidates}


@pytest.mark.slow
def test_indexed_v2_matches_reference_on_600_1000_and_2000(tmp_path):
    root = Path(__file__).resolve().parents[2]
    original = root / 'data' / 'raw'
    if not (original / 'ledger.csv').exists() or not (original / 'settlement.csv').exists():
        raise AssertionError('Original 600-transaction data/raw dataset is required for V2 equivalence.')

    datasets = [(600, pd.read_csv(original / 'ledger.csv'), pd.read_csv(original / 'settlement.csv'))]
    for n in (1000, 2000):
        out = tmp_path / str(n)
        generate(n, 42, out)
        datasets.append((n, pd.read_csv(out / 'ledger.csv'), pd.read_csv(out / 'settlement.csv')))

    for n, ledger, settlement in datasets:
        reference = _candidate_group_set(generate_structural_candidates_reference(ledger, settlement))
        indexed = _candidate_group_set(generate_structural_candidates(ledger, settlement))
        missing = sorted(reference - indexed)[:10]
        extra = sorted(indexed - reference)[:10]
        assert indexed == reference, f'V2 candidate mismatch for n={n}: missing={missing}; extra={extra}'

