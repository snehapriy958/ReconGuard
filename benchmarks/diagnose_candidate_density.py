"""Measure fixed-span record density, V2 window volume, and group growth."""
from __future__ import annotations

import json
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate


def describe_daily(ledger: pd.DataFrame, settlement: pd.DataFrame) -> dict:
    all_records = pd.concat([ledger.assign(_source="ledger"), settlement.assign(_source="settlement")], ignore_index=True)
    all_records["txn_date"] = pd.to_datetime(all_records["txn_date"]).dt.normalize()
    counts = all_records.groupby("txn_date").size()
    return {"date_span_days": int((all_records.txn_date.max() - all_records.txn_date.min()).days + 1),
            "first_date": all_records.txn_date.min().date().isoformat(),
            "last_date": all_records.txn_date.max().date().isoformat(),
            "observed_days": int(counts.size), "total_source_records": int(len(all_records)),
            "mean_records_per_calendar_day": round(len(all_records) / ((all_records.txn_date.max() - all_records.txn_date.min()).days + 1), 4),
            "daily_record_count": {"mean_active_day": round(float(counts.mean()), 4),
                                   "p50": float(counts.quantile(0.5)), "p95": float(counts.quantile(0.95)),
                                   "max": int(counts.max())},
            "ledger_daily": daily_counts(ledger), "settlement_daily": daily_counts(settlement)}


def daily_counts(df: pd.DataFrame) -> dict:
    dates = pd.to_datetime(df.txn_date).dt.normalize()
    c = dates.value_counts().sort_index()
    return {"total_records": int(len(df)), "observed_days": int(c.size),
            "mean_active_day": round(float(c.mean()), 4), "p50": float(c.quantile(0.5)),
            "p95": float(c.quantile(0.95)), "max": int(c.max())}


def window_stats(source: pd.DataFrame, target: pd.DataFrame, before: bool) -> dict:
    src = pd.DataFrame({"date": pd.to_datetime(source.txn_date).dt.normalize()})
    tgt = pd.to_datetime(target.txn_date).dt.normalize()
    source_days = np.sort(src.date.map(pd.Timestamp.toordinal).to_numpy())
    target_days = tgt.map(pd.Timestamp.toordinal).to_numpy()
    counts = []
    for day in target_days:
        if before:
            lo, hi = day - 4, day
        else:
            lo, hi = day, day + 4
        counts.append(int(np.searchsorted(source_days, hi, side="right") -
                          np.searchsorted(source_days, lo, side="left")))
    a = np.asarray(counts)
    return {"targets": len(target), "source_records_per_target_window": {
        "mean": round(float(a.mean()), 4), "p50": float(np.quantile(a, .5)),
        "p95": float(np.quantile(a, .95)), "max": int(a.max())}}


def generated_data(n: int, seed: int, share: float | None):
    td = tempfile.TemporaryDirectory(prefix=f"density-{n}-")
    path = Path(td.name)
    generate(n, seed, path, 1.0, share)
    return td, pd.read_csv(path / "ledger.csv"), pd.read_csv(path / "settlement.csv")


def generated_constant_density(n: int, seed: int, share: float, records_per_day: int):
    td = tempfile.TemporaryDirectory(prefix=f"constant-density-{n}-")
    path = Path(td.name)
    generate(n, seed, path, 1.0, share, records_per_day)
    return td, pd.read_csv(path / "ledger.csv"), pd.read_csv(path / "settlement.csv")


def main():
    report = {"seed": 42, "date_generation": "ground-truth date = 2026-01-01 + randrange(0, 180); settlement dates may lag or extend the span",
              "fixed_density_sizes": [], "constant_density_sizes": [], "candidate_growth_sizes": []}
    for n in (600, 5000, 20000):
        td, ledger, settlement = generated_data(n, 42, None if n == 600 else 0.14)
        try:
            report["fixed_density_sizes"].append({"n_transactions": n,
                "dataset_mode": "legacy" if n == 600 else "four_split_realistic_share_0.14",
                **describe_daily(ledger, settlement),
                "many_to_one_date_window": window_stats(ledger, settlement, before=True),
                "one_to_many_date_window": window_stats(settlement, ledger, before=False)})
        finally:
            td.cleanup()

    for n in (1000, 2000, 4000, 8000, 20000, 50000):
        td, ledger, settlement = generated_constant_density(n, 42, 0.14, 3)
        try:
            report["constant_density_sizes"].append({"n_transactions": n, "records_per_day_parameter": 3,
                **describe_daily(ledger, settlement),
                "many_to_one_date_window": window_stats(ledger, settlement, before=True),
                "one_to_many_date_window": window_stats(settlement, ledger, before=False)})
        finally:
            td.cleanup()

    for n in (500, 1000, 2000):
        td, ledger, settlement = generated_data(n, 42, None)
        try:
            candidates = generate_structural_candidates(ledger, settlement)
            counts = Counter((c.relationship_type_candidate, c.group_size) for c in candidates)
            report["candidate_growth_sizes"].append({"n_transactions": n, "candidate_count": len(candidates),
                "by_type_and_group_size": {
                    f"{typ}_size_{size}": counts[(typ, size)]
                    for typ in ("one_to_many", "many_to_one") for size in (2, 3)}})
        finally:
            td.cleanup()

    for i in range(1, len(report["candidate_growth_sizes"])):
        prior, cur = report["candidate_growth_sizes"][i-1:i+1]
        for size in (2, 3):
            key_size = size
            pcount = sum(v for k, v in prior["by_type_and_group_size"].items() if k.endswith(f"size_{key_size}"))
            ccount = sum(v for k, v in cur["by_type_and_group_size"].items() if k.endswith(f"size_{key_size}"))
            cur.setdefault("growth_exponent_from_previous_size", {})[str(size)] = round(float(np.log(ccount / pcount) / np.log(cur["n_transactions"] / prior["n_transactions"])), 6)

    out = ROOT / "reports" / "benchmarks" / "candidate_density_diagnosis.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"WROTE {out}")


if __name__ == "__main__":
    main()
