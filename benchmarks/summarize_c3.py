"""Build the Phase C3 report from bounded worker output in systems.json."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "reports/benchmarks/systems.json"
DESTINATION = ROOT / "reports/benchmarks/systems_c3.json"
SIZES = (1000, 5000, 10000, 20000)


def main() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    matrices: dict[str, dict] = {}
    for database in ("sqlite", "postgresql"):
        rows = {}
        if database == "postgresql" and not any(
            source.get("runs", {}).get(str(size), {}).get(
                f"phase_c3_bulk_{database}_after"
            )
            for size in SIZES
        ):
            matrices[database] = {
                "available": False,
                "reason": (
                    "Not measured: host port access to PostgreSQL timed out; "
                    "Compose runner setup was stopped during 1.3 GB context transfer."
                ),
                "attempt_log": "logs/phase_c3_bulk_postgresql_full.log",
                "completed_sizes": [],
            }
            continue
        for size in SIZES:
            key = f"phase_c3_bulk_{database}_after"
            result = source.get("runs", {}).get(str(size), {}).get(key)
            if result is None or len(result.get("per_repeat", [])) != 3:
                raise RuntimeError(f"Missing three successful {database} repeats at {size}")
            checks = result.get("equivalence_checks", [])
            if len(checks) != 3 or not all(all(check.values()) for check in checks):
                raise RuntimeError(f"C2 equivalence failed or missing for {database} at {size}: {checks}")
            c2 = source["runs"][str(size)]["phase_c2_after"]
            rows[str(size)] = {
                "database": database,
                "dataset": result["dataset"],
                "candidate_groups": result["summary"]["candidate_groups"],
                "source_records_per_second": result["summary"]["records_per_second"],
                "candidate_groups_per_second": result["summary"]["candidate_groups_per_second"],
                "process_batch_seconds": result["summary"]["process_batch_seconds"],
                "end_to_end_seconds": result["summary"]["end_to_end_seconds"],
                "peak_working_set_mb": result["summary"]["peak_working_set_mb"],
                "stage_seconds": result["summary"]["stage_seconds"],
                "same_output_across_repeats": {
                    "decisions": result["summary"]["same_decisions_across_repeats"],
                    "features": result["summary"]["same_features_across_repeats"],
                    "supporting_contents": result["summary"]["same_supporting_contents_across_repeats"],
                },
                "equivalence_checks_vs_frozen_c2": checks,
                "sql_per_repeat": [run["sql_metrics"] for run in result["per_repeat"]],
                "logs": result["logs"],
                "c2_sqlite_before": {
                    "process_batch_seconds": c2["summary"]["process_batch_seconds"],
                    "stage_seconds": c2["summary"]["stage_seconds"],
                    "sql_per_repeat": [run["sql_metrics"] for run in c2["per_repeat"]],
                },
            }
            if database == "sqlite":
                before_count = c2["per_repeat"][0]["sql_metrics"]["statement_count"]
                after_count = result["per_repeat"][0]["sql_metrics"]["statement_count"]
                rows[str(size)]["sql_statement_reduction_vs_c2"] = {
                    "before": before_count,
                    "after": after_count,
                    "absolute": before_count - after_count,
                    "fraction": (before_count - after_count) / before_count,
                }
        matrices[database] = {"available": True, "sizes": rows}

    report = {
        "schema_version": 1,
        "classification": "Phase C3 bulk persistence benchmark; generated from systems.json worker results.",
        "model_features_thresholds_policy_changed": False,
        "database_scopes": {
            "sqlite": "SQLite in-memory isolated benchmark database.",
            "postgresql": "PostgreSQL 16 isolated reconguard_c3_bench database from docker-compose.yml.",
        },
        "bulk_persistence": {
            "api": "SQLAlchemy Core insert(table).inline() via Session.execute list-of-mappings executemany.",
            "chunk_size_rows": 2000,
            "transaction": "One transaction and one successful commit per batch; failure rolls back batch outputs and commits only FAILED batch/audit state.",
            "audit": "Rows built through record_event, generated event IDs/timestamps at call time, inserted in creation order; audit table remains append-only.",
        },
        "c2_diagnostic_orm_insert_attempt": {
            "status": "superseded; excluded from headline C3 results",
            "reason": "The audit table used one cursor execution per row despite chunked input; the executemany test caught this and the final Core inline insert path fixes it.",
            "worker_runs": source.get("runs", {}).get("20000", {}).get("phase_c3_sqlite_after", {}).get("per_repeat", []),
        },
        "matrices": matrices,
        "reproduction": {
            "sqlite": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c3_bulk_sqlite_full.log -- .venv/Scripts/python.exe benchmarks/systems.py --mode after --phase-c3 --database sqlite --sizes 1000,5000,10000,20000 --repeats 3 --worker-timeout-seconds 1800 --seed 42 --resume",
            "postgresql": ".venv/Scripts/python.exe benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c3_bulk_postgresql_full.log -- .venv/Scripts/python.exe benchmarks/systems.py --mode after --phase-c3 --database postgresql --sizes 1000,5000,10000,20000 --repeats 3 --worker-timeout-seconds 1800 --seed 42 --resume",
        },
    }
    DESTINATION.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(DESTINATION.relative_to(ROOT)),
                      "databases": list(matrices), "sizes": list(map(str, SIZES))}, indent=2))


if __name__ == "__main__":
    main()
