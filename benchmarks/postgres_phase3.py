"""Isolated PostgreSQL Phase 3 benchmark. See --help for invocation.

Requires psutil and a disposable local PostgreSQL 17 instance. Each worker
creates and drops only its own randomly named schema. Never use a production URL.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import socket
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).digest()


def unordered_hash(items):
    return hashlib.sha256(b"".join(sorted(items))).hexdigest()


def validate_offline_file(path, kind):
    """Validate trusted generated input in bounded chunks for offline preloading.

    The public upload validator retains its 1,000-row limit. Check identifiers
    across chunks as well as within each chunk.
    """
    from backend.app.csv_validator import validate_and_parse_csv, MAX_ROWS
    reader = csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline=""))
    header = next(reader)
    records, chunk, seen = [], [], set()
    def consume():
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        writer.writerow(header)
        writer.writerows(chunk)
        parsed, errors = validate_and_parse_csv(buf.getvalue().encode(), kind)
        if errors:
            raise ValueError(f"CSV validation failed {errors[:1]}")
        for record in parsed:
            key = record[kind + "_id"]
            if key in seen:
                raise ValueError(f"Duplicate {kind} identifier across chunks")
            seen.add(key)
        records.extend(parsed)
    for row in reader:
        chunk.append(row)
        if len(chunk) == MAX_ROWS:
            consume()
            chunk.clear()
    if chunk:
        consume()
    return records


class Resources:
    def __init__(self, backend_pid, url):
        import psutil
        self.ps = psutil
        self.url = url
        self.app = psutil.Process()
        server = psutil.Process(backend_pid)
        while server.parent() and server.parent().name().lower().startswith("postgres"):
            server = server.parent()
        self.server = server
        self.stop = threading.Event()
        self.app_peak = self.db_rss_peak = self.db_uss_peak = 0
        self.cpu_samples = []
        self.errors = []
        self.server_cpu_start = {}
        self.server_cpu_last = {}
        self.server_processes_peak = 0
        self.available_memory_min = None
        self.connections_peak = 0
        self.memory_guard_triggered = False

    def sample(self):
        try:
            self.app_peak = max(self.app_peak, self.app.memory_info().rss)
            processes = [self.server] + self.server.children(recursive=True)
            self.server_processes_peak = max(self.server_processes_peak, len(processes))
            rss = uss = 0
            for process in processes:
                try:
                    rss += process.memory_info().rss
                    uss += process.memory_full_info().uss
                    cpu = process.cpu_times()
                    key = (process.pid, process.create_time())
                    value = cpu.user + cpu.system
                    self.server_cpu_start.setdefault(key, value)
                    self.server_cpu_last[key] = value
                except (self.ps.NoSuchProcess, self.ps.AccessDenied, AttributeError):
                    pass
            self.db_rss_peak = max(self.db_rss_peak, rss)
            self.db_uss_peak = max(self.db_uss_peak, uss)
            self.cpu_samples.append(self.ps.cpu_percent(interval=None))
            available = self.ps.virtual_memory().available
            self.available_memory_min = available if self.available_memory_min is None else min(self.available_memory_min, available)
            with self.monitor.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend'")
                self.connections_peak = max(self.connections_peak, cursor.fetchone()[0])
            if available < 1536 * 1024**2 or self.app_peak > 4608 * 1024**2:
                self.memory_guard_triggered = True
                import _thread
                _thread.interrupt_main()
        except (self.ps.Error, OSError) as exc:
            self.errors.append(type(exc).__name__)

    def __enter__(self):
        import psycopg2
        self.monitor = psycopg2.connect(self.url.set(drivername="postgresql").render_as_string(hide_password=False),
                                        application_name="rg_phase3_monitor")
        self.monitor.autocommit = True
        self.ps.cpu_percent(interval=None)
        self.sample()
        def run():
            while not self.stop.wait(0.25):
                self.sample()
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()
        self.sample()
        self.monitor.close()

    def result(self):
        return {"app_peak_rss_bytes": self.app_peak, "postgres_tree_peak_summed_rss_bytes": self.db_rss_peak,
                "postgres_tree_peak_uss_bytes": self.db_uss_peak,
                "postgres_peak_processes": self.server_processes_peak,
                "postgres_peak_client_connections_including_monitor": self.connections_peak,
                "postgres_sampled_cpu_seconds": sum(self.server_cpu_last[k] - v for k, v in self.server_cpu_start.items()),
                "host_available_memory_min_bytes": self.available_memory_min,
                "host_cpu_percent_mean": statistics.mean(self.cpu_samples) if self.cpu_samples else None,
                "sampling_errors": self.errors}


def verify(db, batch_id):
    from sqlalchemy import select, func
    from backend.app.models import batch, source_record, decision, evidence, review, exception, audit
    D, E, R, X, A, S = (decision.ReconciliationDecision, evidence.EvidenceRecord,
                         review.ReviewTask, exception.ExceptionRecord, audit.AuditEvent,
                         source_record.SourceRecord)
    def rows(statement):
        return db.execute(statement.execution_options(stream_results=True, yield_per=2000))
    group_ids, decision_hashes = {}, []
    for r in rows(select(D.id, D.ledger_record_ids, D.settlement_record_ids, D.relationship_type,
                         D.raw_probability, D.calibrated_probability, D.decision, D.workflow_state,
                         D.risk_flags).where(D.batch_id == batch_id)):
        key = [sorted(r[1]), sorted(r[2]), r[3]]
        group_ids[r[0]] = digest(key).hex()
        decision_hashes.append(digest([key, float(r[4]).hex(), float(r[5]).hex(), r[6], r[7], sorted(r[8] or [])]))
    evidence_hashes = []
    for r in rows(select(E.decision_id, E.feature_name, E.feature_value, E.evidence_direction,
                         E.evidence_strength, E.contribution).join(D, E.decision_id == D.id).where(D.batch_id == batch_id)):
        evidence_hashes.append(digest([group_ids[r[0]], r[1], float(r[2]).hex(), r[3], r[4], float(r[5]).hex()]))
    review_hashes = [digest([group_ids[r[0]], *r[1:]]) for r in rows(
        select(R.decision_id, R.status, R.relationship_type, R.calibrated_probability, R.risk_flags,
               R.evidence_snapshot).join(D, R.decision_id == D.id).where(D.batch_id == batch_id))]
    exception_hashes = [digest([group_ids[r[0]], *r[1:]]) for r in rows(
        select(X.decision_id, X.category, X.reason, X.evidence_snapshot)
        .join(D, X.decision_id == D.id).where(D.batch_id == batch_id))]
    audit_hash = hashlib.sha256()
    sequence_count = 0
    for r in rows(select(A.sequence_number, A.entity_type, A.entity_id, A.event_type, A.actor_type,
                         A.actor_id, A.previous_state, A.new_state, A.payload)
                  .where(A.batch_id == batch_id).order_by(A.sequence_number)):
        sequence_count += 1
        if r[0] != sequence_count:
            raise AssertionError("Non-contiguous audit sequence")
        entity = "BATCH" if r[1] == "BATCH" else group_ids.get(r[2])
        if entity is None:
            raise AssertionError(f"Unexpected audit entity type {r[1]}")
        payload = dict(r[8]) if isinstance(r[8], dict) else r[8]
        if r[3] == "BATCH_COMPLETED" and isinstance(payload, dict):
            payload.pop("processing_time_seconds", None)
        audit_hash.update(digest([r[0], r[1], entity, r[3], r[4], r[5], r[6], r[7], payload]))
    source_count = db.scalar(select(func.count()).select_from(S).where(S.batch_id == batch_id))
    counter = db.scalar(select(batch.Batch.audit_sequence).where(batch.Batch.id == batch_id))
    if counter != sequence_count:
        raise AssertionError("Audit counter differs from sequence count")
    return {"decisions": len(decision_hashes), "candidate_group_hash": unordered_hash([digest(v) for v in group_ids.values()]),
            "decision_sha256": unordered_hash(decision_hashes), "evidence_rows": len(evidence_hashes),
            "evidence_sha256": unordered_hash(evidence_hashes), "review_rows": len(review_hashes),
            "review_sha256": unordered_hash(review_hashes), "exception_rows": len(exception_hashes),
            "exception_sha256": unordered_hash(exception_hashes), "source_rows": source_count,
            "audit_rows": sequence_count, "audit_sequence_sha256": audit_hash.hexdigest()}


def worker(args):
    from sqlalchemy import create_engine, event, text, insert
    from sqlalchemy.engine import make_url
    url = make_url(os.environ["RECONGUARD_BENCH_DATABASE_URL"])
    if url.get_backend_name() != "postgresql" or url.host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("A disposable loopback PostgreSQL URL is required")
    schema = "rg_phase3_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as c:
        version = int(c.scalar(text("SHOW server_version_num")))
        if not 170000 <= version < 180000:
            raise ValueError("PostgreSQL 17 required")
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    os.environ["DATABASE_URL"] = url.update_query_dict({"options": f"-csearch_path={schema},public"}).render_as_string(hide_password=False)
    os.environ.pop("RECONLENS_TEST_SQLITE", None)
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        from backend.app import models, pipeline, audit
        from backend.app.db import engine, init_db, SessionLocal
        from backend.app.csv_validator import validate_and_parse_csv
        from alembic import command
        from alembic.config import Config
        setup = time.perf_counter()
        with engine.begin() as c:
            cfg = Config(str(ROOT / "backend/alembic.ini"))
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")
        setup = time.perf_counter() - setup
        with engine.connect() as c:
            pid = c.scalar(text("SELECT pg_backend_pid()"))
            pg_version = c.scalar(text("SELECT version()"))
            ext = c.scalar(text("SELECT count(*) FROM pg_extension WHERE extname='pg_stat_statements'"))
        def pg_stats():
            if not ext:
                return None
            with admin.connect() as c:
                return {str(r[0]): (r[1], r[2], r[3]) for r in c.execute(text(
                    "SELECT queryid::text, sum(calls), sum(rows), sum(total_exec_time) "
                    "FROM public.pg_stat_statements WHERE dbid=(SELECT oid FROM pg_database WHERE datname=current_database()) "
                    "GROUP BY queryid"))}
        import psutil
        startup_rss = psutil.Process().memory_info().rss
        start = time.perf_counter()
        pipeline._load_model_bundle()
        model_seconds = time.perf_counter() - start
        loaded_rss = psutil.Process().memory_info().rss
        start = time.perf_counter()
        if args.offline:
            ledger = validate_offline_file(args.data / "ledger.csv", "ledger")
            settlement = validate_offline_file(args.data / "settlement.csv", "settlement")
            le = se = []
        else:
            ledger, le = validate_and_parse_csv((args.data / "ledger.csv").read_bytes(), "ledger")
            settlement, se = validate_and_parse_csv((args.data / "settlement.csv").read_bytes(), "settlement")
        validation = time.perf_counter() - start
        if le or se:
            raise ValueError(f"CSV validation failed {le[:1]} {se[:1]}")
        if args.mode == "row":
            def row_insert(db, model, rows, *, stage_timings=None, **kwargs):
                statement = insert(model.__table__).inline()
                start = time.perf_counter()
                for row in rows:
                    db.execute(statement, row)
                if stage_timings is not None:
                    stage_timings[f"bulk_insert_{model.__tablename__}_seconds"] = time.perf_counter() - start
                return len(rows)
            pipeline.bulk_insert_rows = audit.bulk_insert_rows = row_insert
        metrics = {"cursor_events": 0, "executemany_events": 0, "begin_events": 0,
                   "commit_events": 0, "rollback_events": 0, "cursor_seconds": 0.0}
        def before(conn, cursor, statement, parameters, context, executemany):
            metrics["cursor_events"] += 1
            metrics["executemany_events"] += int(executemany)
            context._rg_start = time.perf_counter()
        def after(conn, cursor, statement, parameters, context, executemany):
            metrics["cursor_seconds"] += time.perf_counter() - context._rg_start
        def transaction_event(name):
            def count(conn):
                metrics[name + "_events"] += 1
            return count
        event.listen(engine, "before_cursor_execute", before)
        event.listen(engine, "after_cursor_execute", after)
        transaction_listeners = {name: transaction_event(name) for name in ("begin", "commit", "rollback")}
        for name, listener in transaction_listeners.items():
            event.listen(engine, name, listener)
        stats_before = pg_stats()
        timings = {}
        cpu_start = time.process_time()
        with Resources(pid, url) as resources:
            start = time.perf_counter()
            with SessionLocal() as db:
                result = pipeline.process_batch(db, ledger, settlement, timings, workspace_id="phase3")
                batch_id, summary, status = result.id, result.summary, result.status
            elapsed = time.perf_counter() - start
        cpu_seconds = time.process_time() - cpu_start
        stats_after = pg_stats()
        for name in ("before_cursor_execute", "after_cursor_execute"):
            event.remove(engine, name, before if name == "before_cursor_execute" else after)
        for name, listener in transaction_listeners.items():
            event.remove(engine, name, listener)
        # Verification queries are outside the measured request.
        if status != "COMPLETED" or summary.get("failed_candidates"):
            raise AssertionError(f"Batch failed {status} {summary}")
        with SessionLocal() as db:
            correctness = verify(db, batch_id)
            isolation = pipeline.process_batch(db, ledger, settlement, workspace_id="phase3")
            if isolation.id != batch_id:
                raise AssertionError("Idempotency failed")
        with admin.connect() as c:
            relation_bytes = c.scalar(text("SELECT coalesce(sum(pg_total_relation_size(c.oid)),0) FROM pg_class c "
                                           "JOIN pg_namespace n ON n.oid=c.relnamespace "
                                           "WHERE n.nspname=:schema AND c.relkind='r'"), {"schema": schema})
        stats = None
        if stats_before is not None and stats_after is not None:
            delta = [(v[0] - stats_before.get(k, (0, 0, 0))[0], v[1] - stats_before.get(k, (0, 0, 0))[1],
                      v[2] - stats_before.get(k, (0, 0, 0))[2]) for k, v in stats_after.items()]
            stats = {"calls_delta": int(sum(v[0] for v in delta)), "rows_delta": int(sum(v[1] for v in delta)),
                     "execution_ms_delta": float(sum(v[2] for v in delta)),
                     "scope": "whole disposable database including statistics query overhead"}
        output = {"mode": args.mode, "postgres": pg_version, "setup_seconds": setup,
                  "model_load_seconds": model_seconds, "validation_seconds": validation,
                  "process_seconds": elapsed, "end_to_end_seconds": elapsed + validation,
                  "source_records": [len(ledger), len(settlement)], "candidate_groups": summary["candidates_generated"],
                  "decision_counts": [summary[k] for k in ("high_confidence_matches", "needs_review", "likely_no_match")],
                  "records_per_second": (len(ledger) + len(settlement)) / (elapsed + validation),
                  "cpu_seconds_app": cpu_seconds, "sqlalchemy": metrics, "pg_stat_statements": stats,
                  "startup_rss_after_import_bytes": startup_rss, "loaded_model_rss_bytes": loaded_rss,
                  "schema_table_and_index_bytes": int(relation_bytes),
                  "resources": resources.result(), "stage_seconds": timings, "correctness": correctness}
        args.result.write_text(json.dumps(output, indent=2), encoding="utf-8")
        engine.dispose()
    finally:
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@contextmanager
def local_postgres():
    """Start a temporary loopback-only cluster, with normal durability enabled."""
    from sqlalchemy import create_engine, text
    with tempfile.TemporaryDirectory(prefix="rg-pg17-") as tmp:
        root = Path(tmp)
        data = root / "data"
        subprocess.run(["initdb", "-D", str(data), "-U", "reconguard", "-A", "trust", "--no-locale", "-E", "UTF8"],
                       check=True, stdout=subprocess.DEVNULL)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        options = "-h 127.0.0.1 -p %s -c shared_buffers=64MB -c max_connections=30 -c shared_preload_libraries=pg_stat_statements" % port
        subprocess.run(["pg_ctl", "-D", str(data), "-l", str(root / "postgres.log"), "-o", options, "-w", "start"], check=True)
        previous = os.environ.get("RECONGUARD_BENCH_DATABASE_URL")
        try:
            url = f"postgresql+psycopg2://reconguard@127.0.0.1:{port}/postgres"
            engine = create_engine(url)
            with engine.begin() as c:
                c.execute(text("CREATE EXTENSION pg_stat_statements"))
            engine.dispose()
            os.environ["RECONGUARD_BENCH_DATABASE_URL"] = url
            yield
        finally:
            if previous is None:
                os.environ.pop("RECONGUARD_BENCH_DATABASE_URL", None)
            else:
                os.environ["RECONGUARD_BENCH_DATABASE_URL"] = previous
            subprocess.run(["pg_ctl", "-D", str(data), "-m", "fast", "-w", "stop"], check=True)


def main():
    parser = argparse.ArgumentParser(description="Benchmark a disposable loopback PostgreSQL 17 database. Set RECONGUARD_BENCH_DATABASE_URL. Requires psutil.")
    parser.add_argument("--sizes", type=int, nargs="+", default=[250])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--modes", choices=["row", "bulk"], nargs="+", default=["row", "bulk"])
    parser.add_argument("--output", type=Path, required=True, help="New JSON output path; existing files are never overwritten")
    parser.add_argument("--local", action="store_true", help="Start and stop a disposable local PostgreSQL 17 cluster")
    parser.add_argument("--offline-preload", action="store_true", help="Validate generated data in chunks for offline preloading; does not change API limits")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--offline", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--data", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--mode", choices=["row", "bulk"], help=argparse.SUPPRESS)
    parser.add_argument("--result", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args)
        return
    if args.output.exists():
        parser.error("output already exists")
    if args.repeats < 1 or any(n < 1 for n in args.sizes):
        parser.error("sizes and repeats must be positive")
    if args.local:
        with local_postgres():
            run_benchmark(args)
    else:
        run_benchmark(args)


def run_benchmark(args):
    from benchmarks.systems import generate_dataset
    report = {"seed": 42, "method": "isolated schemas and fresh worker processes; row mode inserts each mapping separately",
              "round_trips": "Not measured. Cursor events and server statement calls are distinct from network round trips.", "runs": {}}
    with tempfile.TemporaryDirectory(prefix="rg-phase3-") as tmp:
        tmp = Path(tmp)
        for n in args.sizes:
            data = tmp / str(n)
            generate_dataset(n, 42, data)
            repeat = tmp / (str(n) + "-repro")
            generate_dataset(n, 42, repeat)
            files = ("ledger.csv", "settlement.csv", "_hidden_ledger_truth.csv", "_hidden_settlement_truth.csv", "_hidden_match_map.json")
            fingerprints = {name: hashlib.sha256((data / name).read_bytes()).hexdigest() for name in files}
            if any(hashlib.sha256((repeat / name).read_bytes()).hexdigest() != fingerprints[name] for name in files):
                raise AssertionError("Dataset regeneration mismatch")
            runs = report["runs"][str(n)] = {}
            runs["dataset_sha256"] = fingerprints
            for mode in args.modes:
                results = runs[mode] = []
                for i in range(args.repeats):
                    result = tmp / "result.json"
                    print(f"Running {n} {mode} {i+1}/{args.repeats}", flush=True)
                    command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--data", str(data),
                               "--mode", mode, "--result", str(result), "--output", str(args.output)]
                    if args.offline_preload:
                        command.append("--offline")
                    subprocess.run(command, check=True, cwd=ROOT)
                    results.append(json.loads(result.read_text(encoding="utf-8")))
                latencies = sorted(r["end_to_end_seconds"] for r in results)
                import math
                runs[mode + "_latency"] = {"p50_seconds": statistics.median(latencies),
                                           "p95_nearest_rank_seconds": latencies[math.ceil(.95 * len(latencies)) - 1],
                                           "n": len(latencies)}
            if "row" in runs and "bulk" in runs:
                expected = runs["row"][0]["correctness"]
                if any(r["correctness"] != expected for mode in ("row", "bulk") for r in runs[mode]):
                    raise AssertionError("Row/bulk or repeated-run correctness mismatch")
        with args.output.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
