"""Indexed structural candidate generation, equivalent to the V2 reference.

The preserved, pre-indexed implementation lives in
``blocking_v2_reference.py``. This implementation indexes candidate pairs by
sum inside each distinct date window, then uses binary range lookups for
two-member groups and meet-in-the-middle range joins for three-member groups.
It intentionally has no vendor-name prefilter.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from typing import NamedTuple

import pandas as pd

from ml.candidate_generation.blocking_v2_reference import (
    ABSOLUTE_TOLERANCE_FLOOR,
    DATE_WINDOW_DAYS,
    MAX_GROUP_SIZE,
    RELATIVE_TOLERANCE,
    StructuralCandidate,
    _within_tolerance,
)

CANDIDATES_PER_RECORD_WARNING = 1000


class _Record(NamedTuple):
    day: int
    amount: float
    public_id: str


def _records_by_day(df: pd.DataFrame, id_column: str) -> dict[int, list[_Record]]:
    dates = pd.to_datetime(df["txn_date"], errors="raise")
    buckets: dict[int, list[_Record]] = defaultdict(list)
    for date, amount, public_id in zip(dates, df["amount"], df[id_column]):
        buckets[date.toordinal()].append(_Record(date.toordinal(), float(amount), str(public_id)))
    return buckets


def _target_records(df: pd.DataFrame, id_column: str) -> dict[int, list[tuple[float, str]]]:
    dates = pd.to_datetime(df["txn_date"], errors="raise")
    grouped: dict[int, list[tuple[float, str]]] = defaultdict(list)
    for date, amount, public_id in zip(dates, df["amount"], df[id_column]):
        grouped[date.toordinal()].append((float(amount), str(public_id)))
    return grouped


def _sum_bounds(target: float) -> tuple[float, float]:
    """Broad interval containing every sum accepted by reference tolerance."""
    r = RELATIVE_TOLERANCE
    f = ABSOLUTE_TOLERANCE_FLOOR
    return min(target - f, target / (1.0 + r)), max(target + f, target / (1.0 - r))


def _pair_sum_index(rows: list[_Record]) -> tuple[list[float], list[tuple[int, int]]]:
    values = [(rows[i].amount + rows[j].amount, i, j)
              for i in range(len(rows) - 1) for j in range(i + 1, len(rows))]
    values.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[0] for x in values], [(x[1], x[2]) for x in values]


def _within_date_window(source: dict[int, list[_Record]], day: int, direction: str) -> list[_Record]:
    if direction == "before":
        days = range(day - DATE_WINDOW_DAYS, day + 1)
    else:
        days = range(day, day + DATE_WINDOW_DAYS + 1)
    rows = [record for d in days for record in source.get(d, ())]
    rows.sort(key=lambda r: (r.amount, r.public_id))
    return rows


def _candidate(rows: list[_Record], indexes: tuple[int, ...], single_id: str,
               target_amount: float, relationship: str) -> StructuralCandidate:
    chosen = [rows[i] for i in indexes]
    combined = sum(r.amount for r in chosen)
    if relationship == "many_to_one":
        ledger_ids = tuple(sorted(r.public_id for r in chosen))
        settlement_ids = (single_id,)
        ledger_amount, settlement_amount = combined, target_amount
    else:
        ledger_ids = (single_id,)
        settlement_ids = tuple(sorted(r.public_id for r in chosen))
        ledger_amount, settlement_amount = target_amount, combined
    diff = round(abs(ledger_amount - settlement_amount), 4)
    return StructuralCandidate(
        ledger_ids=ledger_ids, settlement_ids=settlement_ids,
        relationship_type_candidate=relationship, group_size=len(indexes),
        combined_ledger_amount=round(ledger_amount, 2),
        combined_settlement_amount=round(settlement_amount, 2),
        group_amount_difference=diff,
        group_relative_amount_difference=round(diff / max(ledger_amount, 1e-9), 6),
    )


def _search_direction(source_df: pd.DataFrame, source_id: str, target_df: pd.DataFrame,
                      target_id: str, relationship: str, direction: str) -> list[StructuralCandidate]:
    source = _records_by_day(source_df, source_id)
    targets = _target_records(target_df, target_id)
    candidates: dict[tuple[tuple[str, ...], tuple[str, ...]], StructuralCandidate] = {}
    record_degree: Counter[str] = Counter()
    explosion_warned = False

    def add_candidate(candidate: StructuralCandidate) -> None:
        nonlocal explosion_warned
        key = (candidate.ledger_ids, candidate.settlement_ids)
        if key in candidates:
            return
        candidates[key] = candidate
        # Update only this group's degrees. Scanning every record's Counter
        # after every insertion made candidate emission quadratic in the
        # number of source records even when each record had bounded degree.
        crossed_warning = False
        for public_id in (*candidate.ledger_ids, *candidate.settlement_ids):
            record_degree[public_id] += 1
            if record_degree[public_id] >= CANDIDATES_PER_RECORD_WARNING:
                crossed_warning = True
        if crossed_warning and not explosion_warned:
            import warnings
            warnings.warn(
                f"Structural candidate explosion: max at least {CANDIDATES_PER_RECORD_WARNING} candidates per source record "
                f"(warning threshold {CANDIDATES_PER_RECORD_WARNING}); no candidates were dropped.",
                RuntimeWarning,
            )
            explosion_warned = True

    for day, targets_on_day in targets.items():
        rows = _within_date_window(source, day, direction)
        if len(rows) < 2:
            continue
        pair_sums, pair_indices = _pair_sum_index(rows)

        for target_amount, single_id in targets_on_day:
            # The reference first requires each component to be strictly less
            # than the amount on the single-record side.
            eligible = [i for i, row in enumerate(rows) if row.amount < target_amount]
            if len(eligible) < 2:
                continue
            low, high = _sum_bounds(target_amount)

            # Size 2: indexed two-sum range join. Final predicate uses the
            # reference helper verbatim to preserve boundary behavior.
            lo = bisect_left(pair_sums, low)
            hi = bisect_right(pair_sums, high)
            for p in range(lo, hi):
                i, j = pair_indices[p]
                if rows[i].amount >= target_amount or rows[j].amount >= target_amount:
                    continue
                total = rows[i].amount + rows[j].amount
                if not _within_tolerance(total, target_amount):
                    continue
                c = _candidate(rows, (i, j), single_id, target_amount, relationship)
                add_candidate(c)

            if MAX_GROUP_SIZE < 3:
                continue

            # Size 3: meet in the middle. For each eligible third member,
            # range-query indexed pair sums; duplicate permutations collapse
            # to the exact group key, as in the reference's combinations().
            for k in eligible:
                pair_low, pair_high = low - rows[k].amount, high - rows[k].amount
                p_lo = bisect_left(pair_sums, pair_low)
                p_hi = bisect_right(pair_sums, pair_high)
                for p in range(p_lo, p_hi):
                    i, j = pair_indices[p]
                    if k == i or k == j:
                        continue
                    if rows[i].amount >= target_amount or rows[j].amount >= target_amount:
                        continue
                    total = rows[i].amount + rows[j].amount + rows[k].amount
                    if not _within_tolerance(total, target_amount):
                        continue
                    c = _candidate(rows, (i, j, k), single_id, target_amount, relationship)
                    add_candidate(c)
    return list(candidates.values())


def generate_many_to_one_candidates(ledger_df: pd.DataFrame, settlement_df: pd.DataFrame) -> list[StructuralCandidate]:
    """N ledger records (2-3) to one settlement record."""
    return _search_direction(ledger_df, "ledger_id", settlement_df, "settlement_id", "many_to_one", "before")


def generate_one_to_many_candidates(ledger_df: pd.DataFrame, settlement_df: pd.DataFrame) -> list[StructuralCandidate]:
    """One ledger record to N settlement records (2-3)."""
    return _search_direction(settlement_df, "settlement_id", ledger_df, "ledger_id", "one_to_many", "after")


def generate_structural_candidates(ledger_df: pd.DataFrame, settlement_df: pd.DataFrame) -> list[StructuralCandidate]:
    return (generate_many_to_one_candidates(ledger_df, settlement_df)
            + generate_one_to_many_candidates(ledger_df, settlement_df))
