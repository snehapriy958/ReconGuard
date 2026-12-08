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
        load = candidate_load(candidates, len(ledger) + len(settlement),
                              bootstrap_seed=seed + n, include_shape_cis=True)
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
    p.add_argument("--targets", default="16,24,32,48,64", help="Desired approximate mean records per directional four-day window.")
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
              "target_window_volume_to_n_transactions_rule": "target × 36; five inclusive date values in the current four-day tolerance window",
              "results": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for target in (int(v) for v in args.targets.split(",") if v.strip()):
        n = target * 36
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
            print(f"Stopped at window target {target}; see {log}", flush=True)
            break
        report["results"].append(result)
        print(f"Finished target window {target}; report updated", flush=True)
    completed = sorted((x for x in report["results"] if not x.get("timed_out")),
                       key=lambda x: (x["four_day_window_source_records"]["many_to_one"]["mean"]
                                      + x["four_day_window_source_records"]["one_to_many"]["mean"]) / 2)
    crossings = {}
    for threshold in (50, 200):
        crossing = None
        for left, right in zip(completed, completed[1:]):
            x0 = (left["four_day_window_source_records"]["many_to_one"]["mean"]
                  + left["four_day_window_source_records"]["one_to_many"]["mean"]) / 2
            x1 = (right["four_day_window_source_records"]["many_to_one"]["mean"]
                  + right["four_day_window_source_records"]["one_to_many"]["mean"]) / 2
            y0 = left["candidates_per_record"]["mean_candidates_per_record_including_zero"]
            y1 = right["candidates_per_record"]["mean_candidates_per_record_including_zero"]
            if y0 <= threshold < y1:
                crossing = round(x0 + (threshold - y0) * (x1 - x0) / (y1 - y0), 4)
                y0_draws = left["candidates_per_record"]["mean_candidates_per_record_bootstrap_draws"]
                y1_draws = right["candidates_per_record"]["mean_candidates_per_record_bootstrap_draws"]
                draws = [x0 + (threshold - a) * (x1 - x0) / (b - a)
                         for a, b in zip(y0_draws, y1_draws) if a <= threshold < b]
                break
        crossings[str(threshold)] = {"records_per_window": crossing,
                                     "ci95": [round(float(x), 4) for x in np.quantile(draws, [.025, .975])] if crossing is not None and draws else [None, None],
                                     "n_valid_bootstrap_crossings": len(draws) if crossing is not None else 0,
                                     "bootstrap_resamples": 1000, "bootstrap_unit": "source record degree",
                                     "label": "interpolated",
                                     "method": "linear interpolation between adjacent measured means; CI conditions on draws that bracket the threshold"}
    report["interpolated_candidate_load_crossings"] = crossings
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
