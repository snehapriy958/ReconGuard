"""Bounded PostgreSQL persistence measurements. Use a disposable database only."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import date, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Ceilings apply to the fixed workload below and count SQLAlchemy cursor events.
# Each statement is attributed to its first target/FROM table.
TABLE_CEILINGS = {
    "batches": 7, "source_records": 2, "decisions": 2,
    "evidence_records": 2, "review_tasks": 2, "exceptions": 2,
    "audit_events": 2, "transaction": 4, "other": 1,
}
PIPELINE_CEILING = 18


def workload():
    ledger, settlement = [], []
    for i in range(24):
        day = date(2025, 1, 1) + timedelta(days=12 * i)
        common = {"vendor_name": f"Synthetic Vendor {i:02d}", "amount": 100.0 + i,
                  "txn_date": day.isoformat(), "reference_id": f"SYN-{i:03d}",
                  "description": "synthetic invoice"}
        ledger.append(dict(common, ledger_id=f"L-{i:03d}"))
        settlement.append(dict(common, settlement_id=f"S-{i:03d}",
                               amount=common["amount"] * (0.9 if i % 4 == 0 else 1)))
        if i % 4 == 0:
            settlement[-1].update(vendor_name=f"Unrelated Company {i}",
                                  reference_id=f"OTHER-{i}", description="unrelated service")
        elif i % 4 == 1:
            settlement[-1].update(vendor_name=f"Different Merchant {i}", reference_id=f"OTHER-{i}")
        elif i % 4 == 2:
            settlement[-1].update(reference_id=f"OTHER-{i}", description="unrelated service")
    return ledger, settlement


def statement_table(statement):
    sql = statement.lstrip()
    if re.match(r"^(SAVEPOINT|RELEASE|ROLLBACK)\b", sql, re.I):
        return "transaction"
    match = re.match(r"^(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+([\w]+)", sql, re.I)
    if not match and re.match(r"^SELECT\b", sql, re.I):
        match = re.search(r"\bFROM\s+([\w]+)", sql, re.I)
    table = match.group(1).lower() if match else "other"
    return "exceptions" if table == "exception_records" else table


@contextmanager
def count_executions(engine):
    from sqlalchemy import event
    counts = Counter()
    def before(conn, cursor, statement, parameters, context, executemany):
        counts[statement_table(statement)] += 1
    event.listen(engine, "before_cursor_execute", before)
    try:
        yield counts
    finally:
        event.remove(engine, "before_cursor_execute", before)


def ceiling_report(counts):
    actual = sum(counts.values())
    tables = {name: {"actual": counts.get(name, 0), "ceiling": limit}
              for name, limit in TABLE_CEILINGS.items()}
    unknown = {name: n for name, n in counts.items() if name not in TABLE_CEILINGS}
    failures = [name for name, row in tables.items() if row["actual"] > row["ceiling"]]
    if unknown:
        failures.extend(unknown)
    if actual > PIPELINE_CEILING:
        failures.append("pipeline")
    return {"tables": tables, "unknown": unknown, "pipeline": {"actual": actual, "ceiling": PIPELINE_CEILING},
            "exceeded": failures}


def trend_summary(values):
    """An advisory signal for comparable warm runs, never a noisy CI failure."""
    if not values:
        return {"n": 0, "status": "insufficient_samples"}
    ordered = sorted(values)
    result = {"n": len(values), "p50_seconds": statistics.median(values),
              "p95_seconds": ordered[math.ceil(.95 * len(values)) - 1],
              "status": "insufficient_samples"}
    if len(values) >= 20:
        half = len(values) // 2
        first = statistics.median(values[:half])
        last = statistics.median(values[-half:])
        ratio = last / first if first else None
        result.update(first_half_p50=first, last_half_p50=last, ratio=ratio,
                      status="review_slowdown" if ratio and ratio > 1.25 else "within_band")
    return result


def history_comparison(history, fingerprint, p50):
    """Compare only matching environments. Timing changes are advisory."""
    comparable = [r["p50_seconds"] for r in history if r.get("fingerprint") == fingerprint][-10:]
    if len(comparable) < 3:
        return {"status": "insufficient_comparable_runs", "n": len(comparable)}
    baseline = statistics.median(comparable)
    ratio = p50 / baseline if baseline else None
    return {"status": "review_slowdown" if ratio and ratio > 1.25 else "within_band",
            "n": len(comparable), "baseline_p50_seconds": baseline, "ratio": ratio}


def environment_fingerprint(result):
    import sqlalchemy
    cpu = platform.processor()
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        cpu = next((line.split(":", 1)[1].strip() for line in cpuinfo.read_text().splitlines()
                    if line.startswith("model name") and ":" in line), cpu)
    fields = [platform.system(), platform.machine(), cpu, os.cpu_count(), platform.python_version(),
              sqlalchemy.__version__, result["driver"], result["runtime"], result["workload"], result["mode"]]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def byte_chunks(rows, max_bytes=512_000, max_rows=2_000):
    """Experimental JSON-size proxy for benchmark use only."""
    if max_bytes < 1 or max_rows < 1:
        raise ValueError("chunk bounds must be positive")
    chunk, size = [], 0
    for row in rows:
        n = len(json.dumps(row, default=str, separators=(",", ":")).encode("utf-8"))
        if chunk and (size + n > max_bytes or len(chunk) >= max_rows):
            yield chunk
            chunk, size = [], 0
        chunk.append(row)
        size += n
    if chunk:
        yield chunk


def verify_associations(db, batch_id):
    from backend.app.models import source_record, decision, evidence, review, exception, audit
    S, D, E, R, X, A = (source_record.SourceRecord, decision.ReconciliationDecision,
                         evidence.EvidenceRecord, review.ReviewTask, exception.ExceptionRecord,
                         audit.AuditEvent)
    sources = db.query(S).filter_by(batch_id=batch_id).all()
    ledger = {s.id for s in sources if s.record_type == "LEDGER"}
    settlement = {s.id for s in sources if s.record_type == "SETTLEMENT"}
    decisions = db.query(D).filter_by(batch_id=batch_id).all()
    ids = {d.id for d in decisions}
    if not ids or len(ids) != len(decisions) or len(ledger) + len(settlement) != len(sources):
        raise AssertionError("Invalid generated or source identifiers")
    for d in decisions:
        if not set(d.ledger_record_ids) <= ledger or not set(d.settlement_record_ids) <= settlement:
            raise AssertionError("Decision references another batch or record type")
    for model in (E, R, X):
        rows = db.query(model).join(D, model.decision_id == D.id).filter(D.batch_id == batch_id).all()
        if any(row.decision_id not in ids for row in rows):
            raise AssertionError("Invalid downstream decision association")
        actual = Counter(row.decision_id for row in rows)
        expected = Counter({d.id: 5 if model is E else 1 for d in decisions
                            if model is E or (model is R and d.decision == "NEEDS_REVIEW")
                            or (model is X and d.decision == "LIKELY_NO_MATCH")})
        if actual != expected:
            raise AssertionError("Unexpected downstream association counts")
    events = db.query(A).filter_by(batch_id=batch_id).all()
    if len({e.event_id for e in events}) != len(events):
        raise AssertionError("Duplicate generated event ID")
    if any(e.entity_id not in ids for e in events if e.entity_type == "DECISION"):
        raise AssertionError("Invalid audit decision association")
    if any(e.entity_id != batch_id for e in events if e.entity_type == "BATCH"):
        raise AssertionError("Invalid audit batch association")
    return {"source_ids": len(sources), "decision_ids": len(ids), "audit_ids": len(events)}


def run(url, repeats, byte_trial=False):
    # Match the serving profile and never read or rewrite a developer's disk cache.
    os.environ["RECONGUARD_EPHEMERAL_EMBEDDINGS"] = "1"
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker
    from backend.app.db import Base
    from backend.app import demo_sessions  # register tables
    from backend.app.models import batch, source_record, decision, evidence, review, exception, audit
    from backend.app import pipeline
    from backend.app import audit as audit_module
    from backend.app.bulk_persistence import bulk_insert_rows, parameter_safe_chunk_size
    from benchmarks.postgres_phase3 import verify

    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or parsed.host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("A disposable loopback PostgreSQL URL is required")
    if not 1 <= repeats <= 100:
        raise ValueError("repeats must be between 1 and 100")
    schema = "rg_observe_" + uuid.uuid4().hex
    admin = create_engine(parsed)
    engine = create_engine(parsed, connect_args={"options": f"-csearch_path={schema}"})
    factory = sessionmaker(bind=engine)
    ledger, settlement = workload()
    results = []
    original = pipeline.bulk_insert_rows, audit_module.bulk_insert_rows

    def experimental(db, model, rows, *, stage_timings=None, chunk_size=2000):
        cap = parameter_safe_chunk_size(db, model, chunk_size)
        started = time.perf_counter()
        chunks = 0
        for chunk in byte_chunks(rows, max_bytes=16_384, max_rows=cap):
            bulk_insert_rows(db, model, chunk, chunk_size=cap)
            chunks += 1
        if stage_timings is not None:
            key = f"bulk_insert_{model.__tablename__}_seconds"
            stage_timings[key] = stage_timings.get(key, 0.0) + time.perf_counter() - started
        return chunks

    try:
        with admin.begin() as conn:
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        Base.metadata.create_all(engine)
        pipeline._load_model_bundle()
        runtime = {"postgres_version": list(engine.dialect.server_version_info),
                   "driver_version": engine.dialect.dbapi.__version__,
                   "model_sha256": hashlib.sha256(pipeline.MODEL_BUNDLE_PATH.read_bytes()).hexdigest()}
        if byte_trial:
            pipeline.bulk_insert_rows = audit_module.bulk_insert_rows = experimental
        for i in range(repeats + 1):
            timings = {}
            with factory() as db, count_executions(engine) as counts:
                start = time.perf_counter()
                result = pipeline.process_batch(db, ledger, settlement, timings, workspace_id="measurement")
                elapsed = time.perf_counter() - start
                if result.status != "COMPLETED":
                    raise AssertionError(f"batch status {result.status}")
                batch_id = result.id
            with factory() as db:
                correctness = verify(db, batch_id)
                associations = verify_associations(db, batch_id)
            if results and correctness != results[0]["correctness"]:
                raise AssertionError("Repeated-run correctness mismatch")
            report = ceiling_report(counts)
            if report["exceeded"] and not byte_trial:
                raise AssertionError(json.dumps(report))
            if i:
                results.append({"seconds": elapsed, "counts": report, "stage_seconds": timings,
                                "correctness": correctness, "associations": associations})
            # The next run uses the same workload and an empty schema.
            with engine.begin() as conn:
                for table in reversed(Base.metadata.sorted_tables):
                    conn.execute(table.delete())
        return {"mode": "byte_trial" if byte_trial else "fixed",
                "trial_byte_target": 16_384 if byte_trial else None, "warmups": 1,
                "embedding_cache": "ephemeral", "driver": parsed.drivername, "runtime": runtime,
                "workload": {"ledger": len(ledger), "settlement": len(settlement), "seed": "fixed-v2"},
                "trend": trend_summary([r["seconds"] for r in results]), "runs": results}
    finally:
        pipeline.bulk_insert_rows, audit_module.bulk_insert_rows = original
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=25)
    parser.add_argument("--byte-trial", action="store_true")
    parser.add_argument("--history", type=Path, help="Optional bounded local CI trend history")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    url = os.environ.get("RECONGUARD_BENCH_DATABASE_URL")
    if not url:
        parser.error("Set RECONGUARD_BENCH_DATABASE_URL to disposable loopback PostgreSQL")
    result = run(url, args.repeats, args.byte_trial)
    if args.history:
        history_file = args.history / "history.json"
        history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
        fingerprint = environment_fingerprint(result)
        result["history_comparison"] = history_comparison(history, fingerprint, result["trend"]["p50_seconds"])
        history.append({"fingerprint": fingerprint, "p50_seconds": result["trend"]["p50_seconds"],
                        "commit": os.environ.get("GITHUB_SHA", "local")})
        args.history.mkdir(parents=True, exist_ok=True)
        history_file.write_text(json.dumps(history[-20:], indent=2), encoding="utf-8")
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write("## PostgreSQL persistence execution ceilings\n\n")
            f.write("| Target | Maximum actual | Ceiling |\n|---|---:|---:|\n")
            for name, ceiling in TABLE_CEILINGS.items():
                actual = max(r["counts"]["tables"][name]["actual"] for r in result["runs"])
                f.write(f"| {name} | {actual} | {ceiling} |\n")
            actual = max(r["counts"]["pipeline"]["actual"] for r in result["runs"])
            f.write(f"| Pipeline | {actual} | {PIPELINE_CEILING} |\n\n")
            f.write(f"Warm-run trend: {result['trend']}\n")
            if "history_comparison" in result:
                f.write(f"Comparable CI history: {result['history_comparison']}\n")
    print(json.dumps({"trend": result["trend"], "counts": result["runs"][0]["counts"]}, indent=2))


if __name__ == "__main__":
    main()
