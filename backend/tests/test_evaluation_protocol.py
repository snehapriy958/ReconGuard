import pandas as pd
import pytest
from pathlib import Path

from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.candidate_generation.blocking_v2_reference import generate_structural_candidates as generate_structural_candidates_reference
from ml.candidate_generation.blocking_v1 import generate_candidates as generate_v1_candidates
from ml.candidate_generation.blocking_v1_reference import generate_candidates as generate_v1_candidates_reference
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


def test_independent_split_batches_have_disjoint_transaction_and_record_ids(tmp_path):
    split_sizes = {"train": 40, "calibration": 20, "val": 20, "test": 30}
    offset = 0
    seen_gt, seen_ledger, seen_settlement = set(), set(), set()
    for split, size in split_sizes.items():
        out = tmp_path / split
        generate(size, 100 + len(split), out, noise_level=1.0, structural_share=0.24,
                 records_per_day=3, independent_split=split, id_offset=offset)
        offset += size
        gt_l = pd.read_csv(out / "_hidden_ledger_truth.csv")
        gt_s = pd.read_csv(out / "_hidden_settlement_truth.csv")
        assert set(gt_l["_split"]) == {split}
        assert set(gt_s["_split"]) == {split}
        txn_ids = set(gt_l["_gt_txn_id"]) | set(gt_s["_gt_txn_id"].str.split("|", regex=False).explode())
        ledger_ids, settlement_ids = set(gt_l["ledger_id"]), set(gt_s["settlement_id"])
        assert not (seen_gt & txn_ids)
        assert not (seen_ledger & ledger_ids)
        assert not (seen_settlement & settlement_ids)
        seen_gt.update(txn_ids)
        seen_ledger.update(ledger_ids)
        seen_settlement.update(settlement_ids)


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


@pytest.mark.slow
def test_v1_candidate_sets_are_stable_on_600_1000_and_2000(tmp_path):
    root = Path(__file__).resolve().parents[2]
    original = root / 'data' / 'raw'
    if not (original / 'ledger.csv').exists() or not (original / 'settlement.csv').exists():
        raise AssertionError('Original 600-transaction data/raw dataset is required for V1 equivalence.')
    datasets = [(600, pd.read_csv(original / 'ledger.csv'), pd.read_csv(original / 'settlement.csv'))]
    for n in (1000, 2000):
        out = tmp_path / f'v1-{n}'
        generate(n, 42, out)
        datasets.append((n, pd.read_csv(out / 'ledger.csv'), pd.read_csv(out / 'settlement.csv')))
    for n, ledger, settlement in datasets:
        candidates = generate_v1_candidates(ledger, settlement)
        reference = generate_v1_candidates_reference(ledger, settlement)
        assert set(candidates) == set(reference), f'V1 candidate set changed at n={n}'

