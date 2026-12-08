"""Assemble saved benchmark JSONs and cProfile logs into one Phase A1 final report."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def profile_from_log(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    start = text.rfind("\n{")
    if start < 0:
        raise ValueError(f"No cProfile JSON payload in {path}")
    payload = json.loads(text[start + 1:])
    functions = {row["function"]: row for row in payload["functions"]}
    bisect_seconds = sum(row["self_seconds"] for row in payload["top_functions"]
                         if "bisect" in row["function"])
    return {"n": payload["n"], "candidate_count": payload["candidate_count"],
            "profiled_v2_seconds": payload["profiled_v2_seconds"],
            "stages_seconds": {
                "record_and_target_index_build": round(functions["_records_by_day"]["cumulative_seconds"]
                                                       + functions["_target_records"]["cumulative_seconds"], 6),
                "date_window_retrieval_and_sort": functions["_within_date_window"]["cumulative_seconds"],
                "pair_sum_construction_and_sort": functions["_pair_sum_index"]["cumulative_seconds"],
                "bisect_range_lookups_self_time": round(bisect_seconds, 6),
                "candidate_emission": functions["_candidate"]["cumulative_seconds"],
                "dedup_and_degree_warning_bookkeeping": functions["add_candidate"]["cumulative_seconds"],
                "degree_map_full_scan_inside_dedup": next(row["self_seconds"] for row in payload["top_functions"]
                    if row["function"] == "<built-in method builtins.max>")},
            "profile_log": str(path.relative_to(ROOT)).replace("\\", "/")}


def main() -> None:
    profile = [profile_from_log(ROOT / "logs" / f"profile_v2_{n}.log") for n in (8000, 20000)]
    runtime = []
    for n in (8000, 20000, 50000):
        path = ROOT / "reports" / "benchmarks" / f"phase_a1_runtime_{n}.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        case = report["cases"][0]
        runtime.append({"n": n, "candidate_count": case["blocking_counts"]["combined_candidate_count"],
                        "candidates_per_record": case["blocking_counts"]["combined_candidates_per_record"],
                        "cross_join_pairs": case["blocking_counts"]["cross_join_pairs"],
                        "reduction_factor": case["blocking_counts"]["reduction_factor"],
                        "recall_by_relationship_type": case["test_recall_by_relationship_type"],
                        "v1_seconds": case["runtime_seconds"]["v1"],
                        "v2_indexed_seconds": case["runtime_seconds"]["v2_indexed"],
                        "v1_peak_working_set_mb": case["peak_working_set_mb"]["v1"],
                        "v2_peak_working_set_mb": case["peak_working_set_mb"]["v2_indexed"]})
    repetition_path = ROOT / "reports" / "benchmarks" / "phase_a1_runtime_repetitions.json"
    repetitions = json.loads(repetition_path.read_text(encoding="utf-8")) if repetition_path.exists() else None
    if repetitions:
        for row in runtime:
            stat = repetitions["summary_by_size"].get(str(row["n"]), {})
            if stat.get("replicates_completed") == 3:
                row.update({"v1_mean_seconds": stat["v1_mean_seconds"],
                            "v1_mean_seconds_ci95": stat["v1_mean_seconds_ci95"],
                            "v2_mean_seconds": stat["v2_mean_seconds"],
                            "v2_mean_seconds_ci95": stat["v2_mean_seconds_ci95"],
                            "v1_peak_memory_mean_mb": stat["v1_memory_mean_mb"],
                            "v1_peak_memory_mean_ci95": stat["v1_memory_mean_ci95"],
                            "v2_peak_memory_mean_mb": stat["v2_memory_mean_mb"],
                            "v2_peak_memory_mean_ci95": stat["v2_memory_mean_ci95"],
                            "runtime_bootstrap_n_process_runs": stat["n_process_runs"]})
        exponent = repetitions["fitted_v2_log_log_exponent"]["estimate"]
        exponent_ci95 = repetitions["fitted_v2_log_log_exponent"]["ci95"]
    else:
        exponent = float(np.polyfit(np.log([x["n"] for x in runtime]),
                                    np.log([x["v2_indexed_seconds"] for x in runtime]), 1)[0])
        exponent_ci95 = [None, None]
    density = json.loads((ROOT / "reports/benchmarks/density_sweep.json").read_text(encoding="utf-8"))
    a2_cases = []
    for name in ("throughput_5000", "realistic_20000", "structural_enriched_20000"):
        path = ROOT / "reports" / "benchmarks" / f"a2_readiness_{name}.json"
        if path.exists():
            a2_cases.append(json.loads(path.read_text(encoding="utf-8")))
    transfer = json.loads((ROOT / "reports/benchmarks/feature_shift_transfer.json").read_text(encoding="utf-8"))
    report = {"phase": "A1 final runtime, density, A2 readiness",
              "seed": 42, "noise_level": 1.0, "records_per_day": 3,
              "model_retrained": False,
              "pre_optimization_profile": profile,
              "optimized_blocking_runtime": {"runs": runtime, "repeat_report": str(repetition_path.relative_to(ROOT)).replace("\\", "/") if repetitions else None,
                  "fitted_log_log_exponent": {"estimate": round(exponent, 6), "ci95": exponent_ci95,
                      "n_process_runs_per_size": 3 if repetitions else 1,
                      "bootstrap_resamples": 1000 if repetitions else 0,
                      "bootstrap_unit": "independent process run" if repetitions else None},
                  "fit_method": "ordinary least squares of log(runtime) on log(transaction count); three independently timed process runs"},
              "density_sweep": density,
              "a2_readiness_cases": a2_cases,
              "a2_share_selection": json.loads((ROOT / "reports/benchmarks/a2_share_selection.json").read_text(encoding="utf-8")),
              "feature_shift_transfer": transfer,
              "interpretation": {
                  "v2_bottleneck_before_fix": "Repeated max(record_degree.values()) in candidate insertion/dedup; removed by updating/checking only IDs in each candidate.",
                  "candidate_generation_equivalence_test": "run pytest -o addopts= -q backend/tests/test_evaluation_protocol.py::test_indexed_v2_matches_reference_on_600_1000_and_2000",
                  "candidate_load_under_50_window_limit": density["interpolated_candidate_load_crossings"]["50"]["records_per_window"],
                  "candidate_load_under_200_window_crossing": density["interpolated_candidate_load_crossings"]["200"]["records_per_window"]}}
    out = ROOT / "reports" / "benchmarks" / "phase_a1_final.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {out}")


if __name__ == "__main__":
    main()
