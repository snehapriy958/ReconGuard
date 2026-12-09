"""Collect Phase C2 worker logs into reports/benchmarks/systems.json."""
from __future__ import annotations

import json
import statistics
import re
import sys
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.systems import assert_equivalence
REPORT = ROOT / "reports/benchmarks/systems.json"


def worker_result(path: Path) -> dict:
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("SYSTEM_WORKER_RESULT "):
            return json.loads(line.removeprefix("SYSTEM_WORKER_RESULT "))
    raise RuntimeError(f"No completed worker result in {path}")


def cprofile_top15(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    marker = text.find("SYSTEM_CPROFILE_TOP\n")
    if marker < 0:
        raise RuntimeError(f"No cProfile output in {path}")
    rows = []
    for line in text[marker:].splitlines():
        match = re.match(r"\s*(\d+(?:/\d+)?)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(.+)", line)
        if match:
            calls, total, per_call, cumulative, cumulative_per_call, function = match.groups()
            rows.append({"calls": int(calls) if "/" not in calls else calls, "self_seconds": float(total),
                         "self_seconds_per_call": float(per_call),
                         "cumulative_seconds": float(cumulative),
                         "cumulative_seconds_per_call": float(cumulative_per_call),
                         "function": function})
        if len(rows) == 15:
            break
    if len(rows) != 15:
        raise RuntimeError(f"Expected 15 profile rows, found {len(rows)} in {path}")
    return rows


def main() -> None:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    old_runs = report.get("runs", {})
    before_5000 = [worker_result(ROOT / f"logs/systems_before_5000_rep{i}.log") for i in (1, 2)]
    before_5000.append(worker_result(ROOT / "logs/phase_c2_before_snapshot_5000_retry3.log"))
    profile_1000 = worker_result(ROOT / "logs/phase_c2_profile_1000.log")
    profile_1000_log = ROOT / "logs/phase_c2_profile_1000.log"
    after_1000 = worker_result(ROOT / "logs/phase_c2_after_iteration1_1000.log")
    before_1000 = profile_1000
    before_5000_snapshot = before_5000[-1]
    after_5000 = worker_result(ROOT / "logs/phase_c2_after_iteration1_5000.log")
    after2_1000 = worker_result(ROOT / "logs/phase_c2_after_iteration2_1000.log")
    after2_5000 = worker_result(ROOT / "logs/phase_c2_after_iteration2_5000.log")
    equivalence = {
        "1000": assert_equivalence(before_1000, after_1000),
        "5000": assert_equivalence(before_5000_snapshot, after_5000),
    }
    equivalence_iteration2 = {
        "1000": assert_equivalence(before_1000, after2_1000),
        "5000": assert_equivalence(before_5000_snapshot, after2_5000),
    }
    before_1000_times = [row["process_batch_seconds"] for row in
                         old_runs.get("1000", {}).get("before_baseline", {}).get("per_repeat", [])]
    before_5000_times = [row["process_batch_seconds"] for row in before_5000]
    def change_vs_median(values, result):
        baseline_median = statistics.median(values)
        after = result["process_batch_seconds"]
        return {"baseline_median_seconds": baseline_median, "observed_seconds": after,
                "relative_runtime_reduction": (baseline_median - after) / baseline_median}
    section = report.setdefault("phase_c2", {})
    optimized_runs = {
        size: report.get("runs", {}).get(str(size), {}).get("phase_c2_after", {})
        for size in (1000, 5000, 10000, 20000)
    }
    if any(not value.get("per_repeat") for value in optimized_runs.values()):
        raise RuntimeError("The optimized 1k/5k/10k/20k matrix is incomplete")
    log_sizes = [math.log(size) for size, value in optimized_runs.items()
                 if value.get("summary", {}).get("process_batch_seconds", {}).get("p50")]
    log_times = [math.log(value["summary"]["process_batch_seconds"]["p50"])
                 for value in optimized_runs.values()]
    mean_x = statistics.mean(log_sizes)
    mean_y = statistics.mean(log_times)
    scaling_exponent = sum((x - mean_x) * (y - mean_y)
                           for x, y in zip(log_sizes, log_times)) / sum((x - mean_x) ** 2 for x in log_sizes)
    profile_5000_log = ROOT / "logs/phase_c2_profile_5000.log"
    section.update({
        "measurement_database": profile_1000["database"],
        "profiling": {
            "1000": {"source_log": "logs/phase_c2_profile_1000.log",
                     "snapshot": "pre-optimization", "top15_cumulative": cprofile_top15(profile_1000_log)},
            "5000": {"source_log": "logs/phase_c2_profile_5000.log",
                     "snapshot": "after two optimization iterations", "top15_cumulative": cprofile_top15(profile_5000_log)},
            "profile_5000_worker_seconds": worker_result(profile_5000_log)["process_batch_seconds"],
        },
        "timeout_policy": {"worker_seconds": 1800, "process_tree_kill": True,
                           "proof_report": "reports/benchmarks/process_timeouts.json"},
        "optimized_matrix": {
            "description": "Final optimized process_batch matrix; repeated worker outputs and p50/p95/min/max summaries are under runs[SIZE].phase_c2_after.",
            "sizes": {str(size): value for size, value in optimized_runs.items()},
            "fitted_log_log_runtime_exponent": scaling_exponent,
            "all_sizes_completed": True,
            "all_repeats_identical_decisions_features_and_supporting_contents": all(
                value["summary"][key] for value in optimized_runs.values()
                for key in ("same_decisions_across_repeats", "same_features_across_repeats",
                            "same_supporting_contents_across_repeats")),
            "all_unattributed_process_time_below_5_percent": all(
                row["unattributed_process_seconds"] / row["process_batch_seconds"] < .05
                for value in optimized_runs.values() for row in value["per_repeat"]),
        },
        "pre_optimization": {
            "1000_baseline_repeats": old_runs.get("1000", {}).get("before_baseline", {}).get("per_repeat", []),
            "1000_content_snapshot_profiled_run": profile_1000,
            "5000_repeats": before_5000,
        },
        "iteration1": {
            "change": "Cache batch identity across commits; assign decision IDs before persistence; defer pipeline audit flushes to the existing candidate commit.",
            "scope": "Per-candidate commit and append-only event types preserved; model, features, thresholds, and policy unchanged.",
            "post_optimization_snapshots": {"1000": after_1000,
                                             "5000": after_5000},
            "equivalence_checks": equivalence,
            "runtime_vs_pre_optimization_median": {
                "1000": change_vs_median(before_1000_times, after_1000),
                "5000": change_vs_median(before_5000_times, after_5000),
            },
        },
        "iteration2": {
            "change": "Memoize date parsing, normalized vendors, vendor-pair similarities, and in-process embeddings; caches are bounded where pair cardinality can grow.",
            "scope": "Pure deterministic feature computations only; values, model, thresholds and policy unchanged.",
            "post_optimization_snapshots": {"1000": after2_1000, "5000": after2_5000},
            "equivalence_checks": equivalence_iteration2,
            "runtime_vs_pre_optimization_median": {
                "1000": change_vs_median(before_1000_times, after2_1000),
                "5000": change_vs_median(before_5000_times, after2_5000),
            },
        },
        "reproduction": {
            "timeout_proof": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 1 --log logs/phase_c2_timeout_report_proof.log -- .venv/Scripts/python.exe -c \"import time; time.sleep(5)\"",
            "profile_1000": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 900 --log logs/phase_c2_profile_1000.log -- .venv/Scripts/python.exe benchmarks/systems.py --worker-process --profile-worker --data-dir data/benchmarks/phase_c_systems/1000 --size 1000 --repeat 41",
            "profile_5000": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/phase_c2_profile_5000.log -- .venv/Scripts/python.exe benchmarks/systems.py --worker-process --profile-worker --phase-c2 --data-dir data/benchmarks/phase_c_systems/5000 --size 5000 --repeat 91",
        },
    })
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(REPORT.relative_to(ROOT)),
                      "phase_c2_sections": sorted(section)}, indent=2))


if __name__ == "__main__":
    main()
