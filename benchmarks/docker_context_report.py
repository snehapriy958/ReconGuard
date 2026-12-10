"""Measure included workspace file bytes under the repository .dockerignore rules."""
from __future__ import annotations

import json
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEEP_MODELS = {"reconguard_a2_realistic_seed42_ngram_v1.joblib", "reconlens_phase4_final.joblib"}
KEEP_BENCHMARKS = {"baselines.json", "model_large_scale.json", "density_sweep.json"}
KEEP_PHASE4 = {
    "final_held_out_test_evaluation.json", "calibration_report.json",
    "threshold_policy_selected.json", "lightgbm_feature_importance.json",
    "unified_label_assembly_report.json",
}
PRUNED_DIRS = {
    ".venv", "venv", "node_modules", "logs", "cache", ".git", ".github",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".next", "out",
}


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    parts = rel.parts
    if any(part in PRUNED_DIRS for part in parts[:-1]):
        return False
    if parts[0] == "data":
        # Match data/* with the data/demo exception. Keep generated benchmark
        # inputs excluded even if a future rule accidentally re-includes them.
        return len(parts) >= 3 and parts[1] == "demo" and parts[1] != "benchmarks"
    if path.name.endswith((".pyc", ".pyo", ".pyd")) or path.name in {".coverage", "coverage.xml", "server.log"}:
        return False
    if parts[0] == "models":
        return len(parts) == 2 and path.name in KEEP_MODELS
    if parts[:2] == ("reports", "benchmarks"):
        return len(parts) == 3 and path.name in KEEP_BENCHMARKS
    if parts[:2] == ("reports", "phase4"):
        return len(parts) == 3 and path.name in KEEP_PHASE4
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-bytes", type=int,
                        help="Full workspace file-byte sum measured immediately before adding .dockerignore")
    parser.add_argument("--before-files", type=int,
                        help="Full workspace file count measured immediately before adding .dockerignore")
    parser.add_argument("--list-context", action="store_true",
                        help="Print files admitted by the repository ignore-rule model")
    args = parser.parse_args()
    output = ROOT / "reports/benchmarks/phase_r_robustness.json"
    existing = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    prior = existing.get("before_dockerignore", {})
    before_bytes = args.before_bytes if args.before_bytes is not None else prior.get("bytes")
    before_files = args.before_files if args.before_files is not None else prior.get("files")
    if before_bytes is None or before_files is None:
        parser.error("first run requires --before-bytes and --before-files from the pre-ignore file-size measurement")
    after_bytes = 0
    after_files = 0
    included_paths = []
    for current, dirs, files in __import__("os").walk(ROOT):
        current_path = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in PRUNED_DIRS)
        for name in files:
            path = current_path / name
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if included(path):
                after_bytes += size
                after_files += 1
                included_paths.append(path.relative_to(ROOT).as_posix())
    demo_paths = sorted(path for path in included_paths if path.startswith("data/demo/"))
    postgres_log = ROOT / "logs/phase_r_postgres_start.log"
    postgres_error = None
    if postgres_log.exists():
        for line in postgres_log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "unable to get image 'postgres:16'" in line:
                postgres_error = line.strip()
                break
    result = {
        "schema_version": 1,
        "measurement": "sum of file payload bytes in workspace, before and after repository Docker ignore rules; not Docker CLI tar/compressed transfer bytes",
        "before_dockerignore": {"files": before_files, "bytes": before_bytes,
                                "gib": before_bytes / 1024**3,
                                "measurement_time": "Full recursive workspace file-size sum recorded immediately before adding .dockerignore"},
        "after_dockerignore": {"files": after_files, "bytes": after_bytes, "gib": after_bytes / 1024**3,
                               "measurement_time": "Phase R workspace walk using .dockerignore inclusion rules"},
        "excluded_categories": [".venv/venv", "node_modules", "data", "logs", "cache", ".git", "reports caches", "unneeded model artifacts"],
        "retained_runtime_assets": {"models": sorted(KEEP_MODELS), "benchmark_reports": sorted(KEEP_BENCHMARKS),
                                    "phase4_reports": sorted(KEEP_PHASE4)},
        "docker_context_listing": {"measurement": "repository .dockerignore inclusion-rule model; not a Docker CLI transfer size",
                                   "included_file_count": after_files, "included_payload_bytes": after_bytes,
                                   "included_data_demo_files": demo_paths,
                                   "excluded_data_benchmarks": not any(path.startswith("data/benchmarks/") for path in included_paths)},
        "docker_engine_build": {"completed": False, "reason": "Docker Desktop Engine pipe unavailable; see logs/phase_r_docker_build.log and logs/phase_r_docker_ready.log"},
        "postgresql_16_benchmark": {"status": "not_run", "repeats_completed": 0,
                                    "exact_start_error": postgres_error,
                                    "attempt_log": "logs/phase_r_postgres_start.log"},
        "reproduction": ".venv/Scripts/python.exe benchmarks/docker_context_report.py",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    existing.update(result)
    output.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    response = {"report": str(output.relative_to(ROOT)),
                      "before_bytes": before_bytes, "after_bytes": after_bytes,
                      "before_files": before_files, "after_files": after_files,
                      "included_data_demo_files": demo_paths,
                      "excluded_data_benchmarks": not any(path.startswith("data/benchmarks/") for path in included_paths)}
    if args.list_context:
        response["included_context_paths"] = included_paths
    print(json.dumps(response, indent=2))


if __name__ == "__main__":
    main()
