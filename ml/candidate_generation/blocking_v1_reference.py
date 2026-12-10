"""Frozen pre-optimization V1 implementation used for semantic checks."""
from __future__ import annotations

import pandas as pd

AMOUNT_WINDOW_RATIO = 0.05
AMOUNT_WINDOW_FLOOR = 50.0
DATE_WINDOW_DAYS = 7


def generate_candidates(ledger_df: pd.DataFrame, settlement_df: pd.DataFrame) -> list[tuple[str, str]]:
    settlement_df = settlement_df.copy()
    settlement_df["txn_date_parsed"] = pd.to_datetime(settlement_df["txn_date"])
    ledger_df = ledger_df.copy()
    ledger_df["txn_date_parsed"] = pd.to_datetime(ledger_df["txn_date"])
    settlement_df = settlement_df.sort_values("txn_date_parsed").reset_index(drop=True)
    pairs = []
    for _, led in ledger_df.iterrows():
        window = max(led["amount"] * AMOUNT_WINDOW_RATIO, AMOUNT_WINDOW_FLOOR)
        lo, hi = led["amount"] - window, led["amount"] + window
        date_lo = led["txn_date_parsed"] - pd.Timedelta(days=0)
        date_hi = led["txn_date_parsed"] + pd.Timedelta(days=DATE_WINDOW_DAYS)
        candidates = settlement_df[
            (settlement_df["amount"] >= lo) & (settlement_df["amount"] <= hi) &
            (settlement_df["txn_date_parsed"] >= date_lo) & (settlement_df["txn_date_parsed"] <= date_hi)
        ]
        for _, stl in candidates.iterrows():
            pairs.append((led["ledger_id"], stl["settlement_id"]))
    return pairs
