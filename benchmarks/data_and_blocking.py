"""Bounded, reproducible data-generation and candidate-blocking benchmarks."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from collections import Counter
from pathlib import Path

import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.candidate_generation.blocking_v2_reference import _within_tolerance
from ml.data_generation.generate import generate


def current_rss_bytes() -> int:
    if os.name == "nt":
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        c = Counters(); c.cb = ctypes.sizeof(c)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(c.WorkingSetSize)
    import resource
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1024 if os.name != "darwin" else 1))


class PeakRss:
    def __init__(self):
        self.baseline = current_rss_bytes()
        self.peak = self.baseline
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self.stop.wait(0.02):
            self.peak = max(self.peak, current_rss_bytes())

    def __enter__(self):
        self.thread.start(); return self

    def __exit__(self, *_):
        self.peak = max(self.peak, current_rss_bytes())
        self.stop.set(); self.thread.join()


def recall_ci(recovered: list[bool], seed: int) -> dict:
    n = len(recovered)
    if n == 0:
        return {"n_positive_groups": 0, "recovered": 0, "recall": None, "ci95": [None, None], "bootstrap_resamples": 1000}
    values = np.asarray(recovered, dtype=np.int8)
    rng = np.random.default_rng(seed)
    samples = rng.integers(0, n, size=(1000, n))
    draws = values[samples].mean(axis=1)
    return {"n_positive_groups": n, "recovered": int(values.sum()), "recall": round(float(values.mean()), 6),
            "ci95": [round(float(v), 6) for v in np.quantile(draws, [0.025, 0.975])],
            "bootstrap_resamples": 1000, "bootstrap_unit": "ground-truth positive group"}


def degree_summary(counts: Counter, n_records: int, candidate_count: int, bootstrap_seed: int,
                   include_shape_cis: bool = False) -> dict:
    values = np.asarray([*counts.values(), *([0] * max(n_records - len(counts), 0))], dtype=float)
    if len(values):
        rng = np.random.default_rng(bootstrap_seed)
        if include_shape_cis:
            samples = np.asarray([values[rng.integers(0, len(values), size=len(values))]
                                  for _ in range(1000)])
            draws = samples.mean(axis=1)
            p95_draws = np.quantile(samples, .95, axis=1)
            max_draws = samples.max(axis=1)
        else:
            draws = np.asarray([values[rng.integers(0, len(values), size=len(values))].mean()
                                for _ in range(1000)])
        ci95 = [round(float(x), 6) for x in np.quantile(draws, [.025, .975])]
    else:
        ci95 = [None, None]
    result = {"candidate_count": candidate_count, "max_candidates_per_record": max(counts.values(), default=0),
            "mean_candidates_per_record_including_zero": round(sum(counts.values()) / max(n_records, 1), 6),
            "p95_candidates_per_record_including_zero": round(float(np.quantile(values, .95)), 6) if len(values) else 0.0,
            "mean_candidates_per_record_ci95": ci95, "mean_candidates_per_record_n": n_records,
            "mean_candidates_per_record_bootstrap_resamples": 1000,
            "records_with_at_least_one_candidate": len(counts)}
    if include_shape_cis and len(values):
        result.update({"mean_candidates_per_record_bootstrap_draws": [round(float(x), 8) for x in draws],
                       "p95_candidates_per_record_ci95": [round(float(x), 6) for x in np.quantile(p95_draws, [.025, .975])],
                       "max_candidates_per_record_ci95": [round(float(x), 6) for x in np.quantile(max_draws, [.025, .975])],
                       "p95_bootstrap_resamples": 1000, "max_bootstrap_resamples": 1000})
    return result


def candidate_load(candidates, n_records: int, v1: bool = False, bootstrap_seed: int = 42,
                   include_shape_cis: bool = False) -> dict:
    counts = Counter()
    for candidate in candidates:
        ids = candidate if v1 else (*candidate.ledger_ids, *candidate.settlement_ids)
        counts.update(ids)
    return degree_summary(counts, n_records, len(candidates), bootstrap_seed, include_shape_cis)


def relation_type(match: dict) -> str:
    if len(match["ledger_ids"]) == 1 and len(match["settlement_ids"]) == 1:
        return "one_to_one"
    return "one_to_many" if len(match["ledger_ids"]) == 1 else "many_to_one"


def miss_reason(match: dict, ledger_idx: pd.DataFrame, settlement_idx: pd.DataFrame, typ: str) -> str:
    led = [ledger_idx.loc[x] for x in match["ledger_ids"]]
    stl = [settlement_idx.loc[x] for x in match["settlement_ids"]]
    if typ == "one_to_one":
        a, b = led[0], stl[0]
        day_diff = (pd.Timestamp(b.txn_date) - pd.Timestamp(a.txn_date)).days
        if day_diff < 0 or day_diff > 7:
            return "outside_date_window"
        window = max(float(a.amount) * 0.05, 50.0)
        if abs(float(a.amount) - float(b.amount)) > window:
            return "outside_amount_window"
    elif typ == "one_to_many":
        target = float(led[0].amount)
        group_sum = sum(float(x.amount) for x in stl)
        start = pd.Timestamp(led[0].txn_date)
        if any(pd.Timestamp(x.txn_date) < start or (pd.Timestamp(x.txn_date) - start).days > 4 for x in stl):
            return "outside_date_window"
        if any(float(x.amount) >= target for x in stl):
            return "component_not_below_single_side"
        if not _within_tolerance(group_sum, target):
            return "outside_tolerance"
    else:
        target = float(stl[0].amount)
        group_sum = sum(float(x.amount) for x in led)
        end = pd.Timestamp(stl[0].txn_date)
        if any(pd.Timestamp(x.txn_date) > end or (end - pd.Timestamp(x.txn_date)).days > 4 for x in led):
            return "outside_date_window"
        if any(float(x.amount) >= target for x in led):
            return "component_not_below_single_side"
        if not _within_tolerance(group_sum, target):
            return "outside_tolerance"
    return "indexed_search_did_not_return_reference_valid_group"


def run_case(n: int, seed: int, structural_share: float, noise: float,
             records_per_day: int | None = None) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"reconguard-blocking-{n}-") as td:
        data = Path(td)
        generate(n, seed, data, noise, structural_share, records_per_day)
        generation = json.loads((data / "_generation_summary.json").read_text(encoding="utf-8"))
        matches = json.loads((data / "_hidden_match_map.json").read_text(encoding="utf-8"))
        ledger = pd.read_csv(data / "ledger.csv")
        settlement = pd.read_csv(data / "settlement.csv")
        match_counts = Counter()
        for m in matches:
            match_counts[(m["split"], relation_type(m))] += 1
        metadata = {"generation": generation, "records": {"ledger": len(ledger), "settlement": len(settlement)},
                    "positive_groups_by_split_and_type": {f"{split}:{typ}": count
                        for (split, typ), count in sorted(match_counts.items())}}
        print("CASE_METADATA_JSON " + json.dumps(metadata), flush=True)

        with warnings.catch_warnings(record=True) as v1_warnings:
            warnings.simplefilter("always")
            print("BLOCKING_V1_STARTED", flush=True)
            v1_start = time.perf_counter()
            with PeakRss() as v1_memory:
                v1 = blocking_v1(ledger, settlement)
            v1_seconds = time.perf_counter() - v1_start
        v1_peak_mb = round(v1_memory.peak / 2**20, 3)
        print("BLOCKING_V1_DONE " + json.dumps({"runtime_seconds": round(v1_seconds, 6), "peak_working_set_mb": v1_peak_mb}), flush=True)
        with warnings.catch_warnings(record=True) as v2_warnings:
            warnings.simplefilter("always")
            print("BLOCKING_V2_STARTED", flush=True)
            v2_start = time.perf_counter()
            with PeakRss() as v2_memory:
                v2 = generate_structural_candidates(ledger, settlement)
            v2_seconds = time.perf_counter() - v2_start

        v1_set = set(v1)
        v2_set = {(tuple(sorted(c.ledger_ids)), tuple(sorted(c.settlement_ids))) for c in v2}
        by_type: dict[str, list[bool]] = {x: [] for x in ("one_to_one", "one_to_many", "many_to_one")}
        misses = []
        ledger_idx = ledger.set_index("ledger_id")
        settlement_idx = settlement.set_index("settlement_id")
        for m in matches:
            if m["split"] != "test":
                continue
            typ = relation_type(m)
            key = (tuple(sorted(m["ledger_ids"])), tuple(sorted(m["settlement_ids"])))
            recovered = ((key[0][0], key[1][0]) in v1_set if typ == "one_to_one" else key in v2_set)
            by_type[typ].append(recovered)
            if not recovered:
                misses.append({"relationship_type": typ, "ledger_ids": list(key[0]), "settlement_ids": list(key[1]),
                               "reason": miss_reason(m, ledger_idx, settlement_idx, typ)})

        recall = {typ: recall_ci(values, seed + n + i)
                  for i, (typ, values) in enumerate(by_type.items())}
        low_recall_misses = {typ: [m for m in misses if m["relationship_type"] == typ]
                             for typ, metric in recall.items()
                             if metric["recall"] is not None and metric["recall"] < 0.95}
        v1_load = candidate_load(v1, len(ledger) + len(settlement), v1=True, bootstrap_seed=seed + n)
        v2_load = candidate_load(v2, len(ledger) + len(settlement), bootstrap_seed=seed + n + 1)
        total = v1_load["candidate_count"] + v2_load["candidate_count"]
        cross_join = len(ledger) * len(settlement)
        combined_degree = Counter()
        for left, right in v1:
            combined_degree.update((left, right))
        for candidate in v2:
            combined_degree.update((*candidate.ledger_ids, *candidate.settlement_ids))
        combined_load = degree_summary(combined_degree, len(ledger) + len(settlement), total, seed + n + 2)
        deterministic = {"n": n, "seed": seed, "noise_level": noise, "structural_share": structural_share,
                         "records_per_day": records_per_day,
                         "generation": generation, "blocking_counts": {"v1": v1_load, "v2": v2_load,
                                                                         "combined_candidate_count": total,
                                                                         "cross_join_pairs": cross_join,
                                                                         "reduction_factor": round(cross_join / max(total, 1), 6),
                                                                         "combined_candidates_per_record": combined_load},
                         "test_recall_by_relationship_type": recall, "missed_true_groups_when_recall_below_95": low_recall_misses}
        sig = hashlib.sha256(json.dumps({"v1": sorted(v1_set), "v2": sorted([list(x) for x in v2_set]),
                                        "generation": generation}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        result = {**deterministic, "deterministic_signature_sha256": sig,
                "runtime_seconds": {"v1": round(v1_seconds, 6), "v2_indexed": round(v2_seconds, 6)},
                "peak_working_set_mb": {"v1": round(v1_memory.peak / 2**20, 3),
                                         "v2_indexed": round(v2_memory.peak / 2**20, 3)},
                "candidate_explosion_warnings": {"v1": [str(w.message) for w in v1_warnings],
                                                 "v2": [str(w.message) for w in v2_warnings]}}
        print("BLOCKING_V2_DONE " + json.dumps({"runtime_seconds": round(v2_seconds, 6),
                                                "peak_working_set_mb": result["peak_working_set_mb"]["v2_indexed"]}), flush=True)
        return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--noise-level", type=float, default=1.0)
    p.add_argument("--case-timeout-seconds", type=int, default=120)
    p.add_argument("--sizes", default="1000,2000,4000,8000,20000,50000")
    p.add_argument("--structural-share", type=float, default=0.14)
    p.add_argument("--records-per-day", type=int, default=3)
    p.add_argument("--append", action="store_true", help="Append completed results to an existing report.")
    p.add_argument("--worker-size", type=int)
    p.add_argument("--worker-share", type=float)
    p.add_argument("--worker-records-per-day", type=int)
    p.add_argument("--output", type=Path, default=ROOT / "reports/benchmarks/data_and_blocking.json")
    args = p.parse_args()
    if args.worker_size:
        result = run_case(args.worker_size, args.seed, args.worker_share, args.noise_level, args.worker_records_per_day)
        print("CASE_RESULT_JSON " + json.dumps(result), flush=True)
        return

    cases = [(int(n), args.structural_share) for n in args.sizes.split(",") if n.strip()]
    if args.append and args.output.exists():
        report = json.loads(args.output.read_text(encoding="utf-8"))
    else:
        report = {"seed": args.seed, "noise_level": args.noise_level,
              "structural_share": args.structural_share, "records_per_day": args.records_per_day,
              "timeout_seconds_per_case": args.case_timeout_seconds,
              "bootstrap": {"confidence": 0.95, "resamples": 1000,
                            "seed_rule": "benchmark seed + dataset size + relationship index"},
              "runtime_environment": {"python": platform.python_version(), "platform": platform.platform()},
              "cases": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for n, share in cases:
        cohort = "constant_density"
        log = ROOT / "logs" / f"blocking_{cohort}_{n}_rpd{args.records_per_day}_seed{args.seed}.log"
        log.parent.mkdir(exist_ok=True)
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker-size", str(n), "--worker-share", str(share),
               "--worker-records-per-day", str(args.records_per_day),
               "--seed", str(args.seed), "--noise-level", str(args.noise_level)]
        item = {"cohort": cohort, "n": n, "structural_share": share, "records_per_day": args.records_per_day}
        try:
            with log.open("w", encoding="utf-8") as out:
                subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                               timeout=args.case_timeout_seconds, check=True)
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            result = json.loads(next(line.removeprefix("CASE_RESULT_JSON ") for line in lines
                                     if line.startswith("CASE_RESULT_JSON ")))
            item.update(result)
        except subprocess.TimeoutExpired:
            partial_log = log.read_text(encoding="utf-8", errors="replace")
            metadata_line = next((line.removeprefix("CASE_METADATA_JSON ") for line in partial_log.splitlines()
                                  if line.startswith("CASE_METADATA_JSON ")), None)
            v1_line = next((line.removeprefix("BLOCKING_V1_DONE ") for line in partial_log.splitlines()
                            if line.startswith("BLOCKING_V1_DONE ")), None)
            item.update({"timed_out": True, "timeout_seconds": args.case_timeout_seconds, "log": str(log),
                         "partial_metadata": json.loads(metadata_line) if metadata_line else None,
                         "v1_completed_metrics": json.loads(v1_line) if v1_line else None,
                         "last_stage_marker": next((x for x in reversed(partial_log.splitlines())
                                                     if x.startswith("BLOCKING_")), None)})
            report["cases"].append(item)
            report["stopped_at_timeout"] = f"{cohort} {n}"
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Stopped at timeout: {cohort} {n}; see {log}", flush=True)
            return
        report["cases"].append(item)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Finished {cohort} {n}; report updated at {args.output}", flush=True)


if __name__ == "__main__":
    main()
