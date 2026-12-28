"""Execution ceilings and PostgreSQL recovery for a fixed synthetic workload."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
import time

import pytest
from sqlalchemy import event, insert, text
from sqlalchemy.exc import OperationalError

from backend.tests.test_postgres_reliability import pg  # fixture
from backend.app.bulk_persistence import bulk_insert_rows, parameter_safe_chunk_size
from backend.app.idempotency import compute_batch_hash
from backend.app.models.batch import Batch
from backend.app.models.source_record import SourceRecord
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.audit import AuditEvent
from backend.app.pipeline import process_batch
from benchmarks.persistence_regression import (
    byte_chunks, ceiling_report, count_executions, history_comparison, trend_summary, verify_associations, workload,
)


def test_ceiling_and_trend_detection():
    assert "pipeline" in ceiling_report(Counter(batches=100))["exceeded"]
    assert "unexpected_table" in ceiling_report(Counter(unexpected_table=1))["exceeded"]
    assert trend_summary([1.0] * 19)["status"] == "insufficient_samples"
    assert trend_summary([1.0] * 10 + [1.5] * 10)["status"] == "review_slowdown"
    assert trend_summary([1.0] * 20)["status"] == "within_band"
    history = [{"fingerprint": "a", "p50_seconds": 1.0}] * 3
    assert history_comparison(history, "b", 2)["status"] == "insufficient_comparable_runs"
    assert history_comparison(history, "a", 1.3)["status"] == "review_slowdown"
    assert history_comparison(history, "a", 1.1)["status"] == "within_band"
    assert [len(c) for c in byte_chunks([{"v": "a" * 30}, {"v": "b"}, {"v": "c"}], 20)] == [1, 2]


def test_postgres_execution_ceiling_and_commit_replay(pg):
    engine, factory = pg
    ledger, settlement = workload()
    timings = {}
    with factory() as db, count_executions(engine) as counts:
        def submit_and_lose_response():
            completed = process_batch(db, ledger, settlement, timings, workspace_id="ceiling")
            assert completed.status == "COMPLETED"
            _ = completed.id
            raise TimeoutError("response lost after commit")
        with pytest.raises(TimeoutError, match="after commit"):
            submit_and_lose_response()
    report = ceiling_report(counts)
    import json
    print("execution_ceiling " + json.dumps(report, sort_keys=True))
    assert not report["exceeded"], report
    assert timings["persistence_savepoint_seconds"] > 0
    with factory() as db:
        batch_id = db.query(Batch).filter_by(workspace_id="ceiling").one().id
        associations = verify_associations(db, batch_id)
        assert associations["source_ids"] == 48
        decisions_before = {d.id for d in db.query(ReconciliationDecision).filter_by(batch_id=batch_id)}
        events_before = db.query(AuditEvent).filter_by(batch_id=batch_id).count()
        replay = process_batch(db, list(reversed(ledger)), list(reversed(settlement)), workspace_id="ceiling")
        assert replay.id == batch_id and replay.status == "COMPLETED"
        assert db.query(Batch).count() == 1
        assert {d.id for d in db.query(ReconciliationDecision).filter_by(batch_id=batch_id)} == decisions_before
        assert db.query(AuditEvent).filter_by(batch_id=batch_id).count() == events_before + 1
        assert db.query(AuditEvent).filter_by(batch_id=batch_id, event_type="DUPLICATE_SUBMISSION_DETECTED").count() == 1


def test_postgres_ceilings_detect_rowwise_regression(pg, monkeypatch):
    engine, factory = pg
    import backend.app.pipeline as pipeline
    import backend.app.audit as audit

    def rowwise(db, model, rows, **kwargs):
        for row in rows:
            db.execute(insert(model.__table__).inline(), row)
        return len(rows)

    monkeypatch.setattr(pipeline, "bulk_insert_rows", rowwise)
    monkeypatch.setattr(audit, "bulk_insert_rows", rowwise)
    with factory() as db, count_executions(engine) as counts:
        assert process_batch(db, *workload(), workspace_id="rowwise").status == "COMPLETED"
    report = ceiling_report(counts)
    assert {"source_records", "decisions", "evidence_records", "audit_events", "exceptions", "pipeline"} <= set(report["exceeded"])


@pytest.mark.parametrize("timeout_ms", [50, 150, 300])
def test_postgres_lock_timeout_rolls_back_and_retry_recovers(pg, timeout_ms):
    _, factory = pg
    ledger, settlement = workload()
    digest = compute_batch_hash(ledger, settlement)
    with factory() as blocker, factory() as worker:
        blocker.add(Batch(id="blocked", workspace_id="lock-test", batch_hash=digest, status="CREATED"))
        blocker.flush()
        worker.execute(text(f"SET LOCAL lock_timeout = '{timeout_ms}ms'"))
        start = time.monotonic()
        with pytest.raises(OperationalError) as error:
            process_batch(worker, ledger, settlement, workspace_id="lock-test")
        elapsed = time.monotonic() - start
        assert error.value.orig.pgcode == "55P03"
        assert timeout_ms / 1000 * .8 <= elapsed < 10
        print(f"postgres_lock_timeout_ms={timeout_ms} elapsed_seconds={elapsed:.3f}")
        assert worker.scalar(text("SELECT 1")) == 1
        worker.rollback()
        blocker.rollback()
        result = process_batch(worker, ledger, settlement, workspace_id="lock-test")
        assert result.status == "COMPLETED"
        assert worker.query(Batch).count() == 1


def test_postgres_waiting_duplicate_replays_committed_winner(pg):
    engine, factory = pg
    ledger, settlement = workload()
    holding, release, pids = Event(), Event(), Queue()

    def first():
        with factory() as db:
            def hold_commit(session):
                if not session.in_nested_transaction():
                    holding.set()
                    if not release.wait(15):
                        raise TimeoutError("commit barrier")
            event.listen(db, "before_commit", hold_commit)
            result = process_batch(db, ledger, settlement, workspace_id="contended")
            return result.id

    def second():
        with factory() as db:
            db.execute(text("SET LOCAL lock_timeout = '10s'"))
            pids.put(db.scalar(text("SELECT pg_backend_pid()")))
            start = time.monotonic()
            result = process_batch(db, ledger, settlement, workspace_id="contended")
            return result.id, time.monotonic() - start

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(first)
        try:
            assert holding.wait(15)
            retry = pool.submit(second)
            pid = pids.get(timeout=10)
            deadline = time.monotonic() + 8
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                while time.monotonic() < deadline:
                    wait = conn.scalar(text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"), {"pid": pid})
                    if wait == "Lock":
                        break
                    time.sleep(.02)
                else:
                    pytest.fail("Duplicate did not enter a PostgreSQL lock wait")
        finally:
            release.set()
        first_id = winner.result(timeout=15)
        second_id, elapsed = retry.result(timeout=15)
    assert first_id == second_id
    print(f"postgres_contended_duplicate_seconds={elapsed:.3f}")
    with factory() as db:
        assert db.query(Batch).count() == 1
        assert db.query(AuditEvent).filter_by(batch_id=first_id, event_type="DUPLICATE_SUBMISSION_DETECTED").count() == 1


def test_postgres_driver_parameter_budget(pg, monkeypatch):
    engine, factory = pg
    monkeypatch.setattr(engine.dialect, "insertmanyvalues_max_parameters", len(SourceRecord.__table__.columns) * 2)
    with factory() as db:
        db.add(Batch(id="parameter-test", workspace_id="test", batch_hash="test", status="CREATED"))
        db.commit()
        assert parameter_safe_chunk_size(db, SourceRecord, 2000) == 2
        rows = [{"id": f"L{i}", "batch_id": "parameter-test", "record_type": "LEDGER",
                 "public_id": f"L{i}", "raw_data": {"description": "synthetic"}} for i in range(5)]
        calls = []
        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("INSERT INTO source_records"):
                calls.append((executemany, len(parameters)))
        event.listen(engine, "before_cursor_execute", capture)
        try:
            assert bulk_insert_rows(db, SourceRecord, rows) == 3
            db.commit()
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        # psycopg2's SQLAlchemy dialect rewrites these into multi-row INSERTs.
        # The event receives a flat parameter tuple, five values per source row.
        assert calls == [(True, 10), (True, 10), (False, 5)]
        assert db.query(SourceRecord).count() == 5
