"""Bounded fixed-span V2 density sweep; no candidates are capped or dropped."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.data_and_blocking import PeakRss, candidate_load
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate


def window_volume(source: pd.DataFrame, target: pd.DataFrame, before: bool) -> dict:
    src = np.sort(pd.to_datetime(source.txn_date).dt.normalize().map(pd.Timestamp.toordinal).to_numpy())
    tgt = pd.to_datetime(target.txn_date).dt.normalize().map(pd.Timestamp.toordinal).to_numpy()
    left, right = (tgt - 4, tgt) if before else (tgt, tgt + 4)
    counts = np.searchsorted(src, right, side="right") - np.searchsorted(src, left, side="left")
    return {"targets": len(target), "mean": round(float(counts.mean()), 4),
            "p50": float(np.quantile(counts, .5)), "p95": float(np.quantile(counts, .95)),
            "max": int(counts.max())}


def worker(n: int, seed: int, share: float) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"density-sweep-{n}-") as td:
        path = Path(td)
        generate(n, seed, path, 1.0, share)
        generation = json.loads((path / "_generation_summary.json").read_text(encoding="utf-8"))
        ledger = pd.read_csv(path / "ledger.csv")
        settlement = pd.read_csv(path / "settlement.csv")
        volume = {"many_to_one": window_volume(ledger, settlement, True),
                  "one_to_many": window_volume(settlement, ledger, False)}
        metadata = {"n": n, "generation": generation,
                    "records": {"ledger": len(ledger), "settlement": len(settlement)},
                    "four_day_window_source_records": volume}
        print("DENSITY_METADATA_JSON " + json.dumps(metadata), flush=True)
        print("V2_STARTED", flush=True)
        start = time.perf_counter()
        with PeakRss() as memory:
            candidates = generate_structural_candidates(ledger, settlement)
        runtime = time.perf_counter() - start
        load = candidate_load(candidates, len(ledger) + len(settlement))
        result = {**metadata, "v2_candidates": len(candidates), "candidates_per_record": load,
                  "v2_runtime_seconds": round(runtime, 6),
                  "peak_working_set_mb": round(memory.peak / 2**20, 3),
                  "above_50_candidates_per_record": load["mean_candidates_per_record_including_zero"] > 50,
                  "above_200_candidates_per_record": load["mean_candidates_per_record_including_zero"] > 200}
        return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--structural-share", type=float, default=0.14)
    p.add_argument("--targets", default="50,100,200,400,800,1600", help="Desired approximate records per directional four-day window.")
    p.add_argument("--timeout-seconds", type=int, default=180)
    p.add_argument("--worker-n", type=int)
    p.add_argument("--worker-share", type=float)
    p.add_argument("--output", type=Path, default=ROOT / "reports/benchmarks/density_sweep.json")
    args = p.parse_args()
    if args.worker_n:
        result = worker(args.worker_n, args.seed, args.worker_share)
        print("DENSITY_RESULT_JSON " + json.dumps(result), flush=True)
        return

    report = {"seed": args.seed, "span_days": 180, "structural_share": args.structural_share,
              "timeout_seconds_per_density": args.timeout_seconds,
              "candidate_caps_or_drops": False,
              "target_window_volume_to_n_transactions_rule": "target × 45; each side has approximately one source record per transaction across 180 days",
              "results": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for target in (int(v) for v in args.targets.split(",") if v.strip()):
        n = target * 45
        log = ROOT / "logs" / f"density_sweep_target{target}_seed{args.seed}.log"
        log.parent.mkdir(exist_ok=True)
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker-n", str(n),
               "--worker-share", str(args.structural_share), "--seed", str(args.seed)]
        try:
            with log.open("w", encoding="utf-8") as out:
                subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                               timeout=args.timeout_seconds, check=True)
            line = next(x.removeprefix("DENSITY_RESULT_JSON ") for x in log.read_text(encoding="utf-8", errors="replace").splitlines()
                        if x.startswith("DENSITY_RESULT_JSON "))
            result = json.loads(line)
            result["target_four_day_records"] = target
        except subprocess.TimeoutExpired:
            contents = log.read_text(encoding="utf-8", errors="replace").splitlines()
            metadata_line = next((x.removeprefix("DENSITY_METADATA_JSON ") for x in contents
                                  if x.startswith("DENSITY_METADATA_JSON ")), None)
            report["results"].append({"target_four_day_records": target, "n": n,
                "timed_out": True, "timeout_seconds": args.timeout_seconds,
                "partial_metadata": json.loads(metadata_line) if metadata_line else None,
                "last_stage_marker": next((x for x in reversed(contents) if x == "V2_STARTED"), None),
                "log": str(log)})
            report["stopped_at_timeout"] = target
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Stopped at window target {target}; see {log}", flush=True)
            return
        report["results"].append(result)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Finished target window {target}; report updated", flush=True)


if __name__ == "__main__":
    main()
