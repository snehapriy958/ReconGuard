"""Collect independent V2 runtime/memory repetitions with per-process timeouts."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SIZES = (8000, 20000, 50000)
REPETITIONS = 3
SEED = 42


def main() -> None:
    results = {n: [] for n in SIZES}
    for n in SIZES:
        initial = json.loads((ROOT / "reports" / "benchmarks" / f"phase_a1_runtime_{n}.json").read_text(encoding="utf-8"))["cases"][0]
        results[n].append({"replicate": 1, "v1_seconds": initial["runtime_seconds"]["v1"],
                           "v2_seconds": initial["runtime_seconds"]["v2_indexed"],
                           "v1_peak_working_set_mb": initial["peak_working_set_mb"]["v1"],
                           "v2_peak_working_set_mb": initial["peak_working_set_mb"]["v2_indexed"],
                           "candidate_count": initial["blocking_counts"]["combined_candidate_count"],
                           "source": f"reports/benchmarks/phase_a1_runtime_{n}.json"})
        for replicate in (2, 3):
            log = ROOT / "logs" / f"runtime_repeat_{n}_rep{replicate}_seed{SEED}.log"
            report_path = ROOT / "reports" / "benchmarks" / f"runtime_repeat_{n}_rep{replicate}.json"
            cmd = [sys.executable, str(ROOT / "benchmarks" / "data_and_blocking.py"),
                   "--seed", str(SEED), "--sizes", str(n), "--records-per-day", "3",
                   "--case-timeout-seconds", "300", "--output", str(report_path)]
            try:
                with log.open("w", encoding="utf-8") as output:
                    subprocess.run(cmd, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
                                   timeout=300, check=True)
                report = json.loads(report_path.read_text(encoding="utf-8"))
                case = report["cases"][0]
                results[n].append({"replicate": replicate, "v1_seconds": case["runtime_seconds"]["v1"],
                                   "v2_seconds": case["runtime_seconds"]["v2_indexed"],
                                   "v1_peak_working_set_mb": case["peak_working_set_mb"]["v1"],
                                   "v2_peak_working_set_mb": case["peak_working_set_mb"]["v2_indexed"],
                                   "candidate_count": case["blocking_counts"]["combined_candidate_count"],
                                   "source": str(report_path.relative_to(ROOT)).replace("\\", "/")})
            except subprocess.TimeoutExpired:
                results[n].append({"replicate": replicate, "timed_out": True,
                                   "timeout_seconds": 300, "log": str(log)})
                break

    rng = np.random.default_rng(SEED)
    successful = {n: [r for r in rows if not r.get("timed_out")] for n, rows in results.items()}
    boot = {}
    for n, rows in successful.items():
        if len(rows) != REPETITIONS:
            boot[n] = {"replicates_completed": len(rows), "replicates_required": REPETITIONS}
            continue
        v2 = np.asarray([r["v2_seconds"] for r in rows], dtype=float)
        v1 = np.asarray([r["v1_seconds"] for r in rows], dtype=float)
        mem = np.asarray([r["v2_peak_working_set_mb"] for r in rows], dtype=float)
        v1_mem = np.asarray([r["v1_peak_working_set_mb"] for r in rows], dtype=float)
        runtime_means = np.asarray([v2[rng.integers(0, len(v2), size=len(v2))].mean() for _ in range(1000)])
        v1_runtime_means = np.asarray([v1[rng.integers(0, len(v1), size=len(v1))].mean() for _ in range(1000)])
        memory_means = np.asarray([mem[rng.integers(0, len(mem), size=len(mem))].mean() for _ in range(1000)])
        v1_memory_means = np.asarray([v1_mem[rng.integers(0, len(v1_mem), size=len(v1_mem))].mean() for _ in range(1000)])
        boot[n] = {"replicates_completed": len(rows), "n_process_runs": len(rows),
                   "v1_mean_seconds": round(float(v1.mean()), 6),
                   "v1_mean_seconds_ci95": [round(float(x), 6) for x in np.quantile(v1_runtime_means, [.025, .975])],
                   "v2_mean_seconds": round(float(v2.mean()), 6),
                   "v2_mean_seconds_ci95": [round(float(x), 6) for x in np.quantile(runtime_means, [.025, .975])],
                   "v1_memory_mean_mb": round(float(v1_mem.mean()), 3),
                   "v1_memory_mean_ci95": [round(float(x), 3) for x in np.quantile(v1_memory_means, [.025, .975])],
                   "v2_memory_mean_mb": round(float(mem.mean()), 3),
                   "v2_memory_mean_ci95": [round(float(x), 3) for x in np.quantile(memory_means, [.025, .975])],
                   "bootstrap_resamples": 1000, "bootstrap_unit": "independent process run"}
    complete_sizes = [n for n in SIZES if boot.get(n, {}).get("replicates_completed") == REPETITIONS]
    exponent_draws = []
    if len(complete_sizes) == len(SIZES):
        arrays = {n: np.asarray([r["v2_seconds"] for r in successful[n]]) for n in SIZES}
        for _ in range(1000):
            means = [arrays[n][rng.integers(0, len(arrays[n]), size=len(arrays[n]))].mean() for n in SIZES]
            exponent_draws.append(float(np.polyfit(np.log(SIZES), np.log(means), 1)[0]))
        exponent = float(np.polyfit(np.log(SIZES), np.log([np.mean(arrays[n]) for n in SIZES]), 1)[0])
    else:
        exponent = None
    out = {"seed": SEED, "records_per_day": 3, "timeout_seconds_per_process": 300,
           "repetitions_per_size": REPETITIONS, "runs": {str(n): results[n] for n in SIZES},
           "summary_by_size": {str(n): boot[n] for n in SIZES},
           "fitted_v2_log_log_exponent": {"estimate": round(exponent, 6) if exponent is not None else None,
               "ci95": [round(float(x), 6) for x in np.quantile(exponent_draws, [.025, .975])] if exponent_draws else [None, None],
               "n_process_runs_per_size": REPETITIONS if exponent is not None else 0,
               "bootstrap_resamples": 1000, "bootstrap_unit": "independent process run",
               "method": "OLS of log size on log mean V2 runtime, recomputed per bootstrap resample"}}
    path = ROOT / "reports" / "benchmarks" / "phase_a1_runtime_repetitions.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {path}")


if __name__ == "__main__":
    main()
