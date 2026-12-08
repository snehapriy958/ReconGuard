"""Reproducible synthetic data and candidate-blocking scale benchmark."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import random
import tempfile
import threading
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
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


def bootstrap_ci(values: list[int], seed: int) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0, "estimate": None, "ci95": [None, None], "resamples": 1000}
    import numpy as np
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n, size=(1000, n))
    estimates = arr[draws].mean(axis=1)
    return {"n": n, "estimate": round(float(arr.mean()), 6),
            "ci95": [round(float(x), 6) for x in np.quantile(estimates, [0.025, 0.975])],
            "resamples": 1000, "unit": "ground-truth positive group"}


class PeakRss:
    def __init__(self):
        self.peak = current_rss_bytes()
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


def one_run(n_transactions: int, seed: int, noise: float, structural_share: float) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"reconguard-{n_transactions}-") as td:
        data_dir = Path(td)
        generate(n_transactions, seed, data_dir, noise, structural_share)
        ledger = pd.read_csv(data_dir / "ledger.csv")
        settlement = pd.read_csv(data_dir / "settlement.csv")
        matches = json.loads((data_dir / "_hidden_match_map.json").read_text())
        generation = json.loads((data_dir / "_generation_summary.json").read_text())

        start = time.perf_counter()
        with PeakRss() as memory:
            v1 = blocking_v1(ledger, settlement)
            v2 = generate_structural_candidates(ledger, settlement)
        elapsed = time.perf_counter() - start

        v1_set = set(v1)
        v2_set = {(tuple(sorted(c.ledger_ids)), tuple(sorted(c.settlement_ids)), c.relationship_type_candidate)
                  for c in v2}
        keys = {"one_to_one": [], "one_to_many": [], "many_to_one": []}
        hit = {name: set() for name in keys}
        split_group_counts: dict[str, dict[str, int]] = {}
        for m in matches:
            typ = ("one_to_one" if len(m["ledger_ids"]) == len(m["settlement_ids"]) == 1 else
                   "one_to_many" if len(m["ledger_ids"]) == 1 else "many_to_one")
            split = m["split"]
            split_group_counts.setdefault(split, {x: 0 for x in keys})[typ] += 1
            if split != "test":
                continue
            key = (tuple(sorted(m["ledger_ids"])), tuple(sorted(m["settlement_ids"])))
            recovered = ((key[0][0], key[1][0]) in v1_set if typ == "one_to_one" else
                         (key[0], key[1], typ) in v2_set)
            keys[typ].append(int(recovered))
            if recovered:
                hit[typ].add(key)

        # A deterministic signature covers generated public data and candidate identity.
        sig_payload = json.dumps({"ledger": ledger.to_dict("records"), "settlement": settlement.to_dict("records"),
                                  "v1": sorted(v1_set), "v2": sorted([list(x) for x in v2_set])},
                                 sort_keys=True, separators=(",", ":"), default=str).encode()
        cross_join = len(ledger) * len(settlement)
        n_candidates = len(v1) + len(v2)
        return {
            "n_ground_truth_transactions": n_transactions,
            "seed": seed, "noise_level": noise, "structural_share": structural_share,
            "generation": generation,
            "relationship_groups_by_split": split_group_counts,
            "records": {"ledger": len(ledger), "settlement": len(settlement)},
            "blocking": {
                "candidate_count_v1": len(v1), "candidate_count_v2": len(v2),
                "candidate_count_total": n_candidates, "cross_join_pairs": cross_join,
                "reduction_factor": round(cross_join / max(n_candidates, 1), 4),
                "runtime_seconds": round(elapsed, 4), "peak_working_set_mb": round(memory.peak / (1024 * 1024), 2),
                "test_recall_by_relationship_type": {
                    name: bootstrap_ci(keys[name], seed + i + n_transactions)
                    for i, name in enumerate(keys)
                },
            },
            "deterministic_signature_sha256": hashlib.sha256(sig_payload).hexdigest(),
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="5000,20000")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--noise-level", type=float, default=1.0)
    parser.add_argument("--structural-share", type=float, default=0.99)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/benchmarks/data_and_blocking.json")
    args = parser.parse_args()
    report = {"protocol": "four-way ground-truth split; blocking measured across each corpus, recall on test groups",
              "bootstrap": {"confidence": 0.95, "resamples": 1000, "seed_rule": "benchmark seed + dataset size + relationship index"},
              "results": [one_run(int(n), args.seed, args.noise_level, args.structural_share)
                          for n in args.sizes.split(",") if n.strip()]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
