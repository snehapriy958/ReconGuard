"""Bounded Phase C process_batch, API load, and conservation benchmarks."""
from __future__ import annotations

import argparse
import cProfile
import hashlib
import json
import os
import socket
import pstats
import io
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.process_utils import ProcessTreeTimeout, run_with_timeout
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
SIZES = (1000, 5000, 10000, 20000)
OUT = ROOT / "reports/benchmarks/systems.json"
DATA = ROOT / "data/benchmarks/phase_c_systems"


def generate_dataset(n: int, seed: int, target: Path, share: float = .14) -> dict:
    from ml.data_generation.generate import generate
    target.mkdir(parents=True, exist_ok=True)
    generate(n, seed, target, 1.0, share, 3, "test", n * 100)
    return json.loads((target / "_generation_summary.json").read_text(encoding="utf-8"))


def peak_rss_bytes() -> int:
    if os.name == "nt":
        import ctypes
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        c = Counters(); c.cb = ctypes.sizeof(c)
        k = ctypes.WinDLL("kernel32", use_last_error=True); p = ctypes.WinDLL("psapi", use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        p.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        if not p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(c.WorkingSetSize)
    import resource
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1024 if sys.platform != "darwin" else 1))


class PeakRSS:
    def __init__(self, sample_interval_seconds: float = .02):
        self.sample_interval_seconds = sample_interval_seconds
    def __enter__(self):
        import threading
        self.peak = peak_rss_bytes()
        self.stop = threading.Event()
        def sample():
            while not self.stop.wait(self.sample_interval_seconds):
                self.peak = max(self.peak, peak_rss_bytes())
        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self
    def stop_sampling(self):
        if not self.stop.is_set():
            self.stop.set()
            self.thread.join()
            self.peak = max(self.peak, peak_rss_bytes())
    def __exit__(self, *_):
        self.stop_sampling()


def decision_hash(db, batch_id: str) -> str:
    from backend.app.models.decision import ReconciliationDecision
    rows = db.query(ReconciliationDecision).filter_by(batch_id=batch_id).all()
    canonical = []
    for row in rows:
        canonical.append({
            "ledger": sorted(row.ledger_record_ids), "settlement": sorted(row.settlement_record_ids),
            "relationship_type": row.relationship_type, "raw_probability": float(row.raw_probability).hex(),
            "calibrated_probability": float(row.calibrated_probability).hex(),
            "decision": row.decision, "workflow_state": row.workflow_state,
            "risk_flags": sorted(row.risk_flags or []),
        })
    canonical.sort(key=lambda x: (x["ledger"], x["settlement"], x["decision"]))
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def supporting_content_hashes(db, batch_id: str) -> dict:
    from sqlalchemy import func, or_, select
    from backend.app.models.audit import AuditEvent
    from backend.app.models.decision import ReconciliationDecision
    from backend.app.models.evidence import EvidenceRecord
    from backend.app.models.review import ReviewTask
    from backend.app.models.exception import ExceptionRecord
    decision_ids = select(ReconciliationDecision.id).where(ReconciliationDecision.batch_id == batch_id)
    def digest(query, encode_row):
        row_hashes = []
        for row in query.yield_per(5000):
            payload = json.dumps(encode_row(row), sort_keys=True, separators=(",", ":"), allow_nan=False)
            row_hashes.append(hashlib.sha256(payload.encode()).digest())
        row_hashes.sort()
        return len(row_hashes), hashlib.sha256(b"".join(row_hashes)).hexdigest()
    evidence_count, evidence_hash = digest(
        db.query(EvidenceRecord.feature_name, EvidenceRecord.feature_value,
                 EvidenceRecord.evidence_direction, EvidenceRecord.evidence_strength,
                 EvidenceRecord.contribution)
        .filter(EvidenceRecord.decision_id.in_(decision_ids))
        .order_by(EvidenceRecord.feature_name, EvidenceRecord.feature_value,
                  EvidenceRecord.evidence_direction, EvidenceRecord.evidence_strength,
                  EvidenceRecord.contribution),
        lambda row: [row[0], float(row[1]).hex(), row[2], row[3], float(row[4]).hex()])
    review_count, review_hash = digest(
        db.query(ReviewTask.status, ReviewTask.relationship_type, ReviewTask.calibrated_probability,
                 ReviewTask.risk_flags, ReviewTask.evidence_snapshot)
        .filter(ReviewTask.decision_id.in_(decision_ids))
        .order_by(ReviewTask.relationship_type, ReviewTask.status, ReviewTask.calibrated_probability),
        lambda row: [row[0], row[1], float(row[2]).hex(), row[3], row[4]])
    exception_count, exception_hash = digest(
        db.query(ExceptionRecord.category, ExceptionRecord.reason, ExceptionRecord.evidence_snapshot)
        .filter(ExceptionRecord.decision_id.in_(decision_ids))
        .order_by(ExceptionRecord.category, ExceptionRecord.reason),
        lambda row: [row[0], row[1], row[2]])
    event_types = dict(db.query(AuditEvent.event_type, func.count(AuditEvent.id))
                       .filter(or_(AuditEvent.entity_id.in_(decision_ids), AuditEvent.entity_id == batch_id))
                       .group_by(AuditEvent.event_type).order_by(AuditEvent.event_type).all())
    return {
        "evidence_rows": evidence_count, "evidence_sha256": evidence_hash,
        "review_rows": review_count, "review_sha256": review_hash,
        "exception_rows": exception_count, "exception_sha256": exception_hash,
        "audit_event_types": event_types,
    }


def record_conservation(db, batch_id: str, ledger: list[dict], settlement: list[dict]) -> dict:
    """Count unique source-record outcomes with the pipeline's HIGH > REVIEW > NO_MATCH precedence."""
    from backend.app.models.decision import ReconciliationDecision
    priority = {"HIGH_CONFIDENCE_MATCH": 3, "NEEDS_REVIEW": 2, "LIKELY_NO_MATCH": 1}
    decisions = db.query(ReconciliationDecision).filter_by(batch_id=batch_id).all()
    by_side = {
        "ledger": ({str(row["ledger_id"]) for row in ledger}, {}),
        "settlement": ({str(row["settlement_id"]) for row in settlement}, {}),
    }
    for row in decisions:
        level = priority.get(row.decision, 0)
        for side, ids in (("ledger", row.ledger_record_ids), ("settlement", row.settlement_record_ids)):
            ranks = by_side[side][1]
            for record_id in ids:
                key = str(record_id)
                ranks[key] = max(ranks.get(key, 0), level)
    results = {}
    for side, (ids, ranks) in by_side.items():
        counts = {"matched": sum(ranks.get(x, 0) == 3 for x in ids),
                  "review": sum(ranks.get(x, 0) == 2 for x in ids),
                  "exception": sum(ranks.get(x, 0) < 2 for x in ids),
                  "total": len(ids)}
        counts["holds"] = counts["matched"] + counts["review"] + counts["exception"] == counts["total"]
        results[side] = counts
    if not all(row["holds"] for row in results.values()):
        raise AssertionError(f"Record conservation failed: {results}")
    return results


def worker_process(data_dir: Path, size: int, repeat: int, profile: bool = False,
                   database: str = "sqlite") -> None:
    if database == "sqlite":
        os.environ["RECONLENS_TEST_SQLITE"] = "1"
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ.pop("RECONLENS_TEST_SQLITE", None)
        os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://postgres:reconlens@localhost:5432/reconguard_c3_bench")
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from backend.app.csv_validator import validate_and_parse_csv
    from backend.app.db import Base, engine, init_db, SessionLocal
    from sqlalchemy import event
    from backend.app.models.batch import Batch
    from backend.app.pipeline import _load_model_bundle, process_batch
    from backend.app import pipeline as pipeline_module
    from backend.app.workflow import risk as risk_module

    # Import all ORM models before initializing metadata.
    from backend.app import models as _models  # noqa: F401
    Base.metadata.drop_all(bind=engine)
    init_db()
    _load_model_bundle()  # warm the frozen model/backend outside the measured request
    ledger_bytes = (data_dir / "ledger.csv").read_bytes()
    settlement_bytes = (data_dir / "settlement.csv").read_bytes()
    timings: dict[str, float] = {"report_reads_seconds": 0.0, "json_serialization_seconds": 0.0}
    feature_hashes: list[str] = []
    original_feature_extractor = pipeline_module.extract_group_features
    feature_columns = _load_model_bundle()["feature_cols"]
    def capture_feature_hash(*args, **kwargs):
        feature_frame, _metadata = original_feature_extractor(*args, **kwargs)
        values = feature_frame[feature_columns].to_numpy(dtype=np.float64)
        feature_hashes.append(hashlib.sha256(values.tobytes(order="C")).hexdigest())
        return feature_frame, feature_columns
    pipeline_module.extract_group_features = capture_feature_hash
    original_report_read = risk_module._current_structural_recall
    def timed_report_read(*args, **kwargs):
        read_started = time.perf_counter()
        try:
            return original_report_read(*args, **kwargs)
        finally:
            timings["report_reads_seconds"] = timings.get("report_reads_seconds", 0.0) + time.perf_counter() - read_started
    risk_module._current_structural_recall = timed_report_read
    sql_metrics = {"statement_count": 0, "select_count": 0, "by_table": {}}
    def before_sql(conn, cursor, statement, parameters, context, executemany):
        context._reconguard_started = time.perf_counter()
    def after_sql(conn, cursor, statement, parameters, context, executemany):
        elapsed = time.perf_counter() - getattr(context, "_reconguard_started", time.perf_counter())
        normalized = " ".join(statement.strip().split())
        words = normalized.split()
        operation = words[0].upper() if words else "UNKNOWN"
        sql_metrics["statement_count"] += 1
        sql_metrics["select_count"] += operation == "SELECT"
        table = "unknown"
        if len(words) > 1:
            table = words[1].strip('"`[]') if operation in ("INSERT", "UPDATE", "DELETE") else table
            if operation == "INSERT" and len(words) > 2 and words[1].upper() == "INTO":
                table = words[2].strip('"`[]')
            elif operation == "SELECT" and "FROM" in [w.upper() for w in words]:
                table = words[[w.upper() for w in words].index("FROM") + 1].strip('"`[]')
        row = sql_metrics["by_table"].setdefault(table, {"statements": 0, "seconds": 0.0, "by_operation": {}})
        row["statements"] += 1
        row["seconds"] += elapsed
        row["by_operation"][operation] = row["by_operation"].get(operation, 0) + 1
    event.listen(engine, "before_cursor_execute", before_sql)
    event.listen(engine, "after_cursor_execute", after_sql)
    original_json_serializer = getattr(engine.dialect, "_json_serializer", None)
    def timed_json_serializer(value):
        start_json = time.perf_counter()
        try:
            import json as json_module
            return (original_json_serializer or json_module.dumps)(value)
        finally:
            timings["json_serialization_seconds"] = timings.get("json_serialization_seconds", 0.0) + time.perf_counter() - start_json
    engine.dialect._json_serializer = timed_json_serializer
    with PeakRSS(sample_interval_seconds=.25 if profile else .02) as memory:
        start = time.perf_counter()
        led, led_errors = validate_and_parse_csv(ledger_bytes, "ledger")
        stl, stl_errors = validate_and_parse_csv(settlement_bytes, "settlement")
        validation = time.perf_counter() - start
        if led_errors or stl_errors:
            raise RuntimeError(f"generated CSV validation failed: {led_errors[:2]} {stl_errors[:2]}")
        with SessionLocal() as db:
            start = time.perf_counter()
            profiler = cProfile.Profile() if profile else None
            if profiler:
                profiler.enable()
            batch = process_batch(db, led, stl, stage_timings=timings)
            if profiler:
                profiler.disable()
            process_seconds = time.perf_counter() - start
            memory.stop_sampling()
            engine.dialect._json_serializer = original_json_serializer
            event.remove(engine, "before_cursor_execute", before_sql)
            event.remove(engine, "after_cursor_execute", after_sql)
            db.refresh(batch)
            result_hash = decision_hash(db, batch.id)
            supporting_hashes = supporting_content_hashes(db, batch.id)
            summary = batch.summary or {}
            if batch.status != "COMPLETED" or summary.get("failed_candidates", 0):
                raise RuntimeError(f"batch processing failed: {batch.status} {batch.failure_reason}")
            record_counts = record_conservation(db, batch.id, led, stl)
            result = {
                "database": engine.url.get_backend_name(),
                "source_records": {"ledger": len(led), "settlement": len(stl)},
                "candidate_groups": summary["candidates_generated"],
                "decision_counts": {"high": summary["high_confidence_matches"],
                                    "review": summary["needs_review"], "exception": summary["likely_no_match"]},
                "record_conservation": record_counts,
                "process_batch_seconds": process_seconds,
                "validation_seconds": validation,
                "end_to_end_seconds": process_seconds + validation,
                "records_per_second": (len(led) + len(stl)) / (process_seconds + validation),
                "candidate_groups_per_second": summary["candidates_generated"] / (process_seconds + validation),
                "stage_seconds": timings,
                "sql_metrics": {**sql_metrics, "selects_per_candidate": sql_metrics["select_count"] / max(1, summary["candidates_generated"]),
                                "possible_n_plus_one": sql_metrics["select_count"] > max(10, summary["candidates_generated"] * 0.1)},
                "unattributed_process_seconds": max(0.0, process_seconds - sum(timings.get(k, 0.0) for k in (
                    "input_preparation_seconds", "idempotency_query_seconds", "source_record_persistence_seconds",
                    "batch_setup_seconds", "dataframe_preparation_seconds", "blocking_v1", "blocking_v2", "candidate_group_assembly_seconds",
                    "feature_extraction", "model_scoring", "shap_computation_seconds",
                    "candidate_processing_loop_seconds", "batch_finalization_seconds"))),
                "peak_working_set_mb": memory.peak / (1024 ** 2),
                "decision_sha256": result_hash,
                "feature_sha256": feature_hashes[-1] if feature_hashes else None,
                "supporting_content": supporting_hashes,
            }
            if profiler:
                output = io.StringIO()
                pstats.Stats(profiler, stream=output).strip_dirs().sort_stats("cumulative").print_stats(15)
                print("SYSTEM_CPROFILE_TOP\n" + output.getvalue(), flush=True)
    print("SYSTEM_WORKER_RESULT " + json.dumps(result), flush=True)


def summarize_runs(runs: list[dict]) -> dict:
    def stat(key):
        vals = np.asarray([r[key] for r in runs], dtype=float)
        return {"p50": float(np.quantile(vals, .5)), "p95": float(np.quantile(vals, .95)),
                "min": float(vals.min()), "max": float(vals.max()), "repeat_n": len(vals)}
    stage_names = sorted({k for r in runs for k in r["stage_seconds"]})
    return {
        "process_batch_seconds": stat("process_batch_seconds"),
        "end_to_end_seconds": stat("end_to_end_seconds"),
        "records_per_second": stat("records_per_second"),
        "candidate_groups_per_second": stat("candidate_groups_per_second"),
        "peak_working_set_mb": stat("peak_working_set_mb"),
        "stage_seconds": {name: stat_from([
            r["validation_seconds"] if name == "validation" else
            r["unattributed_process_seconds"] if name == "unattributed_process_seconds" else
            r["stage_seconds"].get(name, 0.0)
            for r in runs]) for name in stage_names + ["validation", "unattributed_process_seconds"]},
        "candidate_groups": runs[0]["candidate_groups"],
        "decision_counts": runs[0]["decision_counts"],
        "same_decisions_across_repeats": len({r["decision_sha256"] for r in runs}) == 1,
        "same_features_across_repeats": len({r.get("feature_sha256") for r in runs}) == 1,
        "same_supporting_contents_across_repeats": len({json.dumps(r.get("supporting_content"), sort_keys=True) for r in runs}) == 1,
    }


def stat_from(values: list[float]) -> dict:
    vals = np.asarray(values, dtype=float)
    return {"p50": float(np.quantile(vals, .5)), "p95": float(np.quantile(vals, .95)),
            "min": float(vals.min()), "max": float(vals.max()), "repeat_n": len(vals)}


def assert_equivalence(before: dict, after: dict) -> dict:
    checks = {
        "decisions": before.get("decision_sha256") == after.get("decision_sha256"),
        "features": before.get("feature_sha256") == after.get("feature_sha256"),
        "supporting_content": before.get("supporting_content") == after.get("supporting_content"),
        "features_within_1e_9": before.get("feature_sha256") == after.get("feature_sha256"),
    }
    if not all(checks.values()):
        raise AssertionError(f"before/after output mismatch: {checks}")
    return checks


def run_matrix(mode: str, sizes: tuple[int, ...], repeats: int, timeout: int, seed: int,
               resume: bool = False, phase_c2: bool = False, phase_c3: bool = False,
               database: str = "sqlite") -> None:
    env = os.environ.copy()
    env.update({"RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    if database == "sqlite":
        env["RECONLENS_TEST_SQLITE"] = "1"
        env.pop("DATABASE_URL", None)
    else:
        env.pop("RECONLENS_TEST_SQLITE", None)
        env["DATABASE_URL"] = os.environ.get(
            "RECONGUARD_C3_DATABASE_URL",
            "postgresql+psycopg2://postgres:reconlens@localhost:5432/reconguard_c3_bench",
        )
    report = json.loads(OUT.read_text()) if OUT.exists() else {
        "schema_version": 1, "scope": "Warm-process_batch; synthetic generated batches; n-gram serving backend; SQLite in-memory persistence.",
        "seed": seed, "records_per_day": 3, "structural_share": .14,
        "repeat_count_requested": repeats, "per_worker_timeout_seconds": timeout,
        "optimization": None, "runs": {}}
    report["seed"] = seed
    report["repeat_count_requested"] = repeats
    report["per_worker_timeout_seconds"] = timeout
    matrix_args = ("--phase-c2 " if phase_c2 else "") + ("--phase-c3 " if phase_c3 else "")
    report["reproduction"] = {
        "command": ("python benchmarks/run_bounded.py --timeout-seconds 21600 "
                    "--log logs/phase_c_systems_reproduction.log -- "
                    f"python benchmarks/systems.py --mode after {matrix_args}--sizes 1000,5000,10000,20000 "
                    f"--repeats {repeats} --worker-timeout-seconds {timeout} --seed {seed}"),
        "script": "benchmarks/systems.py", "seed": seed,
        "records_per_day": 3, "structural_share": 0.14,
        "per_worker_timeout_seconds": timeout, "repeats": repeats,
    }
    if mode == "after":
        optimization_key = "phase_c2_optimization" if phase_c2 else "optimization"
        report[optimization_key] = ({
            "change": "Iteration 1 removes per-candidate Batch SELECTs and redundant audit flushes; iteration 2 memoizes pure date/vendor feature computations.",
            "scope": "At most two iterations; model, feature values, thresholds and policy unchanged; per-candidate commit and append-only audit retained.",
        } if phase_c2 else {
            "change": "Compute the benchmark-backed KNOWN_LOW_GENERALIZATION explanation only when that flag is requested.",
            "scope": "One implementation iteration; model, thresholds, policy and decisions unchanged.",
        })
    mode_key = (f"phase_c3_bulk_{database}_{mode}" if phase_c3 else
                (f"phase_c2_{mode}" if phase_c2 else
                 (f"{mode}_baseline" if mode == "before" else "after_optimization")))
    if phase_c2:
        report["phase_c2_method"] = {
            "database": "SQLite in-memory", "timeouts_enforced": True,
            "timeout_implementation": "Windows Job Object kill-on-close with taskkill fallback; POSIX process group kill",
            "scope": "C2 before/after process_batch throughput attribution and equivalence",
        }
    if phase_c3:
        report["phase_c3_bulk_method"] = {
            "database": database,
            "postgresql_database": "reconguard_c3_bench" if database == "postgresql" else None,
            "baseline": "The frozen C2 optimized output snapshot for the same generated dataset.",
            "timeout_seconds_per_worker": timeout,
            "bulk_insert_chunk_size": 2000,
        }
    for size in sizes:
        target = DATA / str(size)
        if not (target / "ledger.csv").exists():
            meta = generate_dataset(size, seed, target)
        else:
            meta = json.loads((target / "_generation_summary.json").read_text(encoding="utf-8"))
        existing = report.get("runs", {}).get(str(size), {}).get(mode_key, {}) if resume else {}
        runs = list(existing.get("per_repeat", []))
        if len(runs) >= repeats:
            if mode == "after" and phase_c3:
                reference_runs = report.get("runs", {}).get(str(size), {}).get("phase_c2_after", {}).get("per_repeat", [])
                if not reference_runs:
                    raise RuntimeError(f"Missing frozen C2 output snapshot for {size} records")
                report["runs"][str(size)][mode_key]["equivalence_checks"] = [
                    assert_equivalence(reference_runs[0], run) for run in runs]
                OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Already have {len(runs)} {mode} repeats at size={size}; resume skips it.", flush=True)
            continue
        for repeat in range(len(runs) + 1, repeats + 1):
            log_prefix = "systems_c2" if phase_c2 else "systems"
            if phase_c3:
                log_prefix = f"systems_c3_bulk_{database}"
            log = ROOT / "logs" / f"{log_prefix}_{mode}_{size}_rep{repeat}.log"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker-process",
                   "--data-dir", str(target), "--size", str(size), "--repeat", str(repeat),
                   "--database", database]
            try:
                with log.open("w", encoding="utf-8") as stream:
                    run_with_timeout(cmd, cwd=ROOT, env=env, stdout=stream,
                                     timeout_seconds=timeout, check=True)
                line = next(x.removeprefix("SYSTEM_WORKER_RESULT ") for x in
                            log.read_text(encoding="utf-8", errors="replace").splitlines()
                            if x.startswith("SYSTEM_WORKER_RESULT "))
                runs.append(json.loads(line))
            except ProcessTreeTimeout as exc:
                report.setdefault("incomplete_runs", []).append({"mode": mode, "size": size,
                    "repeat": repeat, "timed_out": True, "timeout_seconds": timeout,
                    "elapsed_seconds": exc.elapsed_seconds,
                    "process_tree_terminated": exc.tree_terminated,
                    "log": str(log.relative_to(ROOT))})
                OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(f"Timed out at {mode} size={size} repeat={repeat}; stopped matrix.", flush=True)
                return
            report.setdefault("runs", {}).setdefault(str(size), {})[mode_key] = {
                "dataset": {"n_ground_truth_transactions": meta["n_ground_truth_txns"],
                            "ledger_records": meta["n_ledger_records"],
                            "settlement_records": meta["n_settlement_records"],
                            "structural_type_counts": meta["structural_type_counts"]},
                "per_repeat": runs, "summary": summarize_runs(runs),
                "logs": [f"logs/{log_prefix}_{mode}_{size}_rep{i}.log" for i in range(1, repeat+1)]}
            before_key = "phase_c2_before" if phase_c2 else "before_baseline"
            before = report["runs"][str(size)].get(before_key)
            if mode == "after" and phase_c3:
                reference_runs = report.get("runs", {}).get(str(size), {}).get("phase_c2_after", {}).get("per_repeat", [])
                if not reference_runs:
                    raise RuntimeError(f"Missing frozen C2 output snapshot for {size} records")
                report["runs"][str(size)][mode_key]["equivalence_checks"] = [
                    assert_equivalence(reference_runs[0], run) for run in runs]
            elif mode == "after" and before:
                comparable_before = next((row for row in before["per_repeat"]
                                          if row.get("feature_sha256") and row.get("supporting_content")), None)
                outputs = []
                for index, run in enumerate(runs):
                    if comparable_before is not None:
                        outputs.append(assert_equivalence(comparable_before, run))
                report["runs"][str(size)][mode_key]["equivalence_checks"] = outputs
            elif mode == "after" and phase_c2 and str(size) in ("1000", "5000"):
                baseline = report.get("phase_c2", {}).get("pre_optimization", {})
                snapshot = (baseline.get("1000_content_snapshot_profiled_run") if size == 1000 else
                            (baseline.get("5000_repeats") or [None])[-1])
                if snapshot:
                    report["runs"][str(size)][mode_key]["equivalence_checks"] = [
                        assert_equivalence(snapshot, run) for run in runs]
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Completed {mode} size={size} repeat={repeat}/{repeats}", flush=True)
    print(json.dumps({"report": str(OUT.relative_to(ROOT)), "mode": mode,
                      "sizes": sizes, "repeat_count": repeats}, indent=2), flush=True)


def worker_conservation(count: int, seed: int) -> None:
    os.environ["RECONLENS_TEST_SQLITE"] = "1"
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from backend.app.db import Base, engine, init_db, SessionLocal
    from backend.app.pipeline import _load_model_bundle, process_batch
    from backend.app import models as _models  # noqa: F401
    from ml.data_generation.generate import generate
    from backend.app.csv_validator import validate_and_parse_csv
    from benchmarks.data_and_blocking import PeakRss
    import tempfile
    import pandas as pd
    Base.metadata.drop_all(bind=engine); init_db(); _load_model_bundle()
    checks = []
    for i in range(count):
        n = 12 + (i * 37) % 89
        share = .05 + ((i * 17) % 46) / 100
        with tempfile.TemporaryDirectory(prefix=f"systems-conservation-{i}-") as td:
            path = Path(td)
            generate(n, seed + i, path, 1.0, share, 3, "test", i * 1000)
            led, le = validate_and_parse_csv((path / "ledger.csv").read_bytes(), "ledger")
            stl, se = validate_and_parse_csv((path / "settlement.csv").read_bytes(), "settlement")
            if le or se:
                raise RuntimeError("Generated varied batch did not validate")
            Base.metadata.drop_all(bind=engine); init_db()
            with SessionLocal() as db:
                batch = process_batch(db, led, stl)
                db.refresh(batch)
                record_counts = record_conservation(db, batch.id, led, stl)
                financials = (batch.summary or {}).get("financials", {})
                sides = {}
                for side in ("ledger", "settlement"):
                    row = financials.get(side, {})
                    parts = sum(float(row.get(f"{name}_amount", 0.0) or 0.0)
                                for name in ("matched", "review", "exception"))
                    total = float(row.get("total_amount", 0.0) or 0.0)
                    sides[side] = abs(parts - total) < .01
                held = (batch.status == "COMPLETED" and not (batch.summary or {}).get("failed_candidates")
                        and all(sides.values()) and all(row["holds"] for row in record_counts.values()))
                checks.append({"batch_index": i, "transactions": n, "structural_share": share,
                               "ledger_records": len(led), "settlement_records": len(stl),
                               "record_counts": record_counts,
                               "conservation_ledger": sides["ledger"], "conservation_settlement": sides["settlement"],
                               "held": held})
                if not held:
                    raise RuntimeError(f"conservation failed on generated batch {i}: {checks[-1]}")
    print("CONSERVATION_RESULT " + json.dumps({"held": len(checks), "out_of": count,
          "all_held": all(x["held"] for x in checks), "transactions_range": [min(x["transactions"] for x in checks), max(x["transactions"] for x in checks)],
          "structural_share_range": [min(x["structural_share"] for x in checks), max(x["structural_share"] for x in checks)],
          "batches": checks}), flush=True)


def api_worker(data_dir: Path, concurrency: int, requests_per_endpoint: int) -> dict:
    import httpx
    base = os.environ["SYSTEMS_API_BASE"]
    timeout = httpx.Timeout(600)
    with httpx.Client(timeout=timeout) as client:
        response = client.post(f"{base}/batches/upload", files={
            "ledger_file": ("ledger.csv", (data_dir / "ledger.csv").read_bytes(), "text/csv"),
            "settlement_file": ("settlement.csv", (data_dir / "settlement.csv").read_bytes(), "text/csv"),
        })
        response.raise_for_status()
        upload = response.json()
        if upload["status"] != "COMPLETED":
            raise RuntimeError(f"Upload did not complete: {upload}")
        post_seconds = response.elapsed.total_seconds()
    paths = ("/health", "/batches", "/analytics/portfolio", "/model/evaluation")
    get_results = {}
    for path in paths:
        def one(_):
            start = time.perf_counter()
            r = httpx.get(f"{base}{path}", timeout=timeout)
            if r.status_code != 200:
                raise RuntimeError(f"GET {path} returned {r.status_code}: {r.text[:200]}")
            return time.perf_counter() - start
        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            latency = list(pool.map(one, range(requests_per_endpoint)))
        elapsed = time.perf_counter() - start
        get_results[path] = {"requests": len(latency), "concurrency": concurrency,
                             "requests_per_second": len(latency) / elapsed,
                             "latency_p50_seconds": float(np.quantile(latency, .5)),
                             "latency_p95_seconds": float(np.quantile(latency, .95)),
                             "latency_min_seconds": min(latency), "latency_max_seconds": max(latency)}
    return {"upload": {"status": upload["status"], "batch_id": upload["batch_id"],
                       "duration_seconds": post_seconds, "requests_per_second": 1 / post_seconds,
                       "concurrency": 1}, "get_endpoints": get_results}


def run_api_load(data_dir: Path, concurrency: int, requests_per_endpoint: int, timeout: int) -> None:
    import httpx
    env = os.environ.copy()
    env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env["SYSTEMS_API_BASE"] = base
    os.environ["SYSTEMS_API_BASE"] = base
    server_log = ROOT / "logs/phase_c_api_server.log"
    server_log.parent.mkdir(exist_ok=True)
    with server_log.open("w", encoding="utf-8") as stream:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.api.main:app",
                                 "--host", "127.0.0.1", "--port", str(port)],
                                cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            ready = False
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError(f"API process exited; see {server_log}")
                try:
                    if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                        ready = True; break
                except Exception:
                    time.sleep(.5)
            if not ready:
                raise TimeoutError(f"API did not become ready; see {server_log}")
            result = api_worker(data_dir, concurrency, requests_per_endpoint)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait(timeout=10)
    report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"schema_version": 1}
    meta = json.loads((data_dir / "_generation_summary.json").read_text(encoding="utf-8"))
    result["upload"]["ledger_records"] = meta["n_ledger_records"]
    result["upload"]["settlement_records"] = meta["n_settlement_records"]
    report["api_load"] = {"framework": "FastAPI over local HTTP via uvicorn", "api_server_log": str(server_log.relative_to(ROOT)),
                          "generated_upload_data": str(data_dir.relative_to(ROOT)),
                          "get_requests_per_endpoint": requests_per_endpoint,
                          "get_concurrency": concurrency, "single_mid_size_post": result["upload"],
                          "get_endpoints": result["get_endpoints"]}
    OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"api_load": report["api_load"]}, indent=2), flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("before", "after"))
    p.add_argument("--sizes", default=",".join(map(str, SIZES)))
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--worker-timeout-seconds", type=int, default=900)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--worker-process", action="store_true")
    p.add_argument("--data-dir", type=Path)
    p.add_argument("--size", type=int)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--profile-worker", action="store_true")
    p.add_argument("--conservation-count", type=int)
    p.add_argument("--conservation-worker", type=int)
    p.add_argument("--api-load", action="store_true")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--requests-per-endpoint", type=int, default=40)
    p.add_argument("--api-timeout-seconds", type=int, default=900)
    p.add_argument("--rebuild-summaries", action="store_true")
    p.add_argument("--resume", action="store_true", help="Continue after already successful repeats in systems.json")
    p.add_argument("--phase-c2", action="store_true", help="Store results separately from prior Phase C runs")
    p.add_argument("--phase-c3", action="store_true", help="Store bulk-persistence results against frozen C2 snapshots")
    p.add_argument("--database", choices=("sqlite", "postgresql"), default="sqlite")
    p.add_argument("--record-interruption", nargs=2, type=int, metavar=("SIZE", "REPEAT"),
                   help="Record an operator-stopped worker in systems.json from its log timestamps")
    a = p.parse_args()
    if a.worker_process:
        worker_process(a.data_dir, a.size, a.repeat, a.profile_worker, a.database); return
    if a.conservation_worker:
        worker_conservation(a.conservation_worker, a.seed); return
    if a.conservation_count:
        # Run invariant batches in an isolated, explicitly time-bounded worker.
        env = os.environ.copy(); env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash"})
        log = ROOT / "logs/phase_c_conservation_worker.log"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--conservation-worker", str(a.conservation_count), "--seed", str(a.seed)]
        with log.open("w", encoding="utf-8") as stream:
            try:
                run_with_timeout(cmd, cwd=ROOT, env=env, stdout=stream,
                                 timeout_seconds=a.worker_timeout_seconds, check=True)
            except ProcessTreeTimeout as exc:
                stream.write(f"\nTIMED_OUT_SECONDS {a.worker_timeout_seconds}\n")
                stream.write(f"TIMEOUT_ELAPSED_SECONDS {exc.elapsed_seconds:.6f}\n")
                stream.write(f"PROCESS_TREE_TERMINATED {str(exc.tree_terminated).lower()}\n")
                report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"schema_version": 1}
                report.setdefault("incomplete_runs", []).append({
                    "mode": "conservation", "timed_out": True,
                    "timeout_seconds": a.worker_timeout_seconds,
                    "elapsed_seconds": exc.elapsed_seconds,
                    "process_tree_terminated": exc.tree_terminated,
                    "log": str(log.relative_to(ROOT)),
                })
                OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                raise SystemExit(124)
        line = next(x.removeprefix("CONSERVATION_RESULT ") for x in log.read_text(encoding="utf-8").splitlines()
                    if x.startswith("CONSERVATION_RESULT "))
        report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"schema_version": 1}
        report["conservation_invariant"] = json.loads(line)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["conservation_invariant"], indent=2), flush=True)
        return
    if a.api_load:
        data = DATA / "api_upload"
        if not (data / "ledger.csv").exists():
            generate_dataset(1000, a.seed, data)
        run_api_load(data, a.concurrency, a.requests_per_endpoint, a.api_timeout_seconds); return
    if a.record_interruption:
        size, repeat = a.record_interruption
        log = ROOT / "logs" / f"systems_after_{size}_rep{repeat}.log"
        report = json.loads(OUT.read_text(encoding="utf-8"))
        elapsed = max(0.0, time.time() - log.stat().st_mtime)
        entry = {"mode": "after", "size": size, "repeat": repeat,
                 "operator_interrupted": True, "reason": "Worker exceeded its configured per-repeat bound without the parent recording timeout; stopped to avoid leaving a long process unbounded.",
                 "configured_timeout_seconds": report["per_worker_timeout_seconds"],
                 "observed_elapsed_seconds_at_recording": elapsed,
                 "worker_log": str(log.relative_to(ROOT)),
                 "later_sizes_not_started": [x for x in SIZES if x > size]}
        report.setdefault("incomplete_runs", []).append(entry)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(entry, indent=2), flush=True)
        return
    if a.rebuild_summaries:
        report = json.loads(OUT.read_text(encoding="utf-8"))
        for size_rows in report.get("runs", {}).values():
            for mode_rows in size_rows.values():
                mode_rows["summary"] = summarize_runs(mode_rows["per_repeat"])
        after = {
            "change": "Compute the benchmark-backed KNOWN_LOW_GENERALIZATION explanation only when that flag is requested.",
            "scope": "One implementation iteration; model, thresholds, policy and decisions unchanged.",
        }
        if "after_optimization" in report.get("runs", {}).get("1000", {}):
            earlier = report["runs"]["1000"].get("before_baseline", {}).get("per_repeat", [])
            later = report["runs"]["1000"]["after_optimization"].get("per_repeat", [])
            if earlier and later:
                after["decision_hashes_match_before_at_1000"] = all(
                    row["decision_sha256"] == earlier[0]["decision_sha256"] for row in later
                )
        report["optimization"] = after
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"recomputed_summaries": True, "report": str(OUT.relative_to(ROOT))}))
        return
    if not a.mode:
        p.error("--mode is required unless --api-load or --conservation-count is used")
    run_matrix(a.mode, tuple(int(x) for x in a.sizes.split(",")), a.repeats,
               a.worker_timeout_seconds, a.seed, a.resume, a.phase_c2, a.phase_c3, a.database)


if __name__ == "__main__":
    main()
