"""Run against a disposable PostgreSQL database via RECONGUARD_TEST_POSTGRES_URL."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy import text
from sqlalchemy.schema import CreateSchema, DropSchema
from sqlalchemy.orm import sessionmaker

from backend.app.api.main import app
from backend.app.db import Base, get_db
from backend.app.security import Principal, issue_token
from backend.app.models.batch import Batch
from backend.app.models.audit import AuditEvent
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.review import ReviewTask
from backend.app.models.source_record import SourceRecord
from backend.app.models.evidence import EvidenceRecord
from backend.app.pipeline import process_batch
from backend.app.audit import get_batch_audit_trail
from backend.tests.test_transaction_reliability import fixture_records


@pytest.fixture
def pg():
    url = os.getenv("RECONGUARD_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set RECONGUARD_TEST_POSTGRES_URL to a disposable PostgreSQL database")
    if not url.startswith("postgresql"):
        pytest.fail("PostgreSQL URL required")
    admin = create_engine(url)
    schema = "rg_test_" + uuid.uuid4().hex
    with admin.begin() as conn:
        conn.execute(CreateSchema(schema))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)

        def dependency():
            with factory() as db:
                yield db

        app.dependency_overrides[get_db] = dependency
        yield engine, factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))
        admin.dispose()


def headers(workspace, subject):
    return {"Authorization": "Bearer " + issue_token(Principal(workspace, subject, "reviewer"))}


def request(path, payload, workspace="one", subject="alice"):
    client = TestClient(app)
    try:
        return client.post(path, json=payload, headers=headers(workspace, subject))
    finally:
        client.close()


def test_concurrent_duplicate_requests_and_workspace_isolation(pg):
    engine, factory = pg
    ledger, settlement = fixture_records()
    payload = {"ledger_records": ledger, "settlement_records": settlement}
    barrier = Barrier(2, timeout=30)

    def collide(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO batches "):
            barrier.wait()

    event.listen(engine, "before_cursor_execute", collide)
    try:
        def run_pipeline():
            with factory() as db:
                batch = process_batch(db, ledger, settlement, workspace_id="one")
                return batch.id, batch.status
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run_pipeline) for _ in range(2)]
            responses = [f.result(timeout=90) for f in futures]
    finally:
        event.remove(engine, "before_cursor_execute", collide)
    ids = [r[0] for r in responses]
    assert ids[0] == ids[1]
    assert all(r[1] == "COMPLETED" for r in responses)
    retry = request("/batches", payload, "one", "alice")
    assert retry.status_code == 200 and retry.json()["batch_id"] == ids[0]
    other = request("/batches", payload, "two", "carol")
    assert other.status_code == 200 and other.json()["batch_id"] != ids[0]
    with factory() as db:
        assert db.query(Batch).count() == 2
        assert db.query(SourceRecord).count() == 8
        events = get_batch_audit_trail(db, ids[0])
        assert [e.sequence_number for e in events] == list(range(1, len(events) + 1))
        assert sum(e.event_type == "BATCH_CREATED" for e in events) == 1
        assert sum(e.event_type == "DUPLICATE_SUBMISSION_DETECTED" for e in events) == 2
    with TestClient(app) as client:
        assert client.get(f"/batches/{ids[0]}/audit", headers=headers("two", "carol")).status_code == 404


def test_concurrent_review_resolutions_preserve_winner(pg):
    engine, factory = pg
    with factory.begin() as db:
        db.add(Batch(id="b", workspace_id="one", batch_hash="h", status="COMPLETED"))
        db.add(ReconciliationDecision(
            id="d", batch_id="b", ledger_record_ids=["l"], settlement_record_ids=["s"],
            relationship_type="one_to_one", raw_probability=.5, calibrated_probability=.5,
            high_threshold=.9, low_threshold=.2, decision="NEEDS_REVIEW", workflow_state="NEEDS_REVIEW",
            risk_flags=[]))
        db.add(ReviewTask(id="r", decision_id="d", status="OPEN", relationship_type="one_to_one",
                          calibrated_probability=.5, risk_flags=[]))
    barrier = Barrier(2, timeout=30)

    def collide(conn, cursor, statement, parameters, context, executemany):
        if "FOR UPDATE" in statement and "review_tasks" in statement:
            barrier.wait()

    event.listen(engine, "before_cursor_execute", collide)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(request, "/reviews/r/approve", {}, "one", "alice")
            b = pool.submit(request, "/reviews/r/reject", {}, "one", "bob")
            responses = [a.result(timeout=90), b.result(timeout=90)]
    finally:
        event.remove(engine, "before_cursor_execute", collide)
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = "alice" if responses[0].status_code == 200 else "bob"
    with factory() as db:
        review = db.get(ReviewTask, "r")
        decision = db.get(ReconciliationDecision, "d")
        events = get_batch_audit_trail(db, "b")
        assert review.assigned_reviewer == winner
        assert decision.decision == "NEEDS_REVIEW" and decision.calibrated_probability == .5
        assert decision.workflow_state == ("APPROVED_BY_REVIEWER" if winner == "alice" else "REJECTED_BY_REVIEWER")
        assert len(events) == 1 and events[0].actor_id == winner and events[0].sequence_number == 1


def test_postgres_partial_write_rollback_and_retry(pg, monkeypatch):
    _, factory = pg
    import backend.app.pipeline as pipeline
    original = pipeline.bulk_insert_rows
    failed = False

    def inject(db, model, rows, **kwargs):
        nonlocal failed
        if model is EvidenceRecord and not failed:
            failed = True
            original(db, model, rows[:1], **kwargs)
            raise RuntimeError("injected")
        return original(db, model, rows, **kwargs)

    monkeypatch.setattr(pipeline, "bulk_insert_rows", inject)
    with factory() as db:
        batch = process_batch(db, *fixture_records(), workspace_id="one")
        batch_id = batch.id
        assert batch.status == "FAILED"
        assert db.query(SourceRecord).count() == db.query(ReconciliationDecision).count() == db.query(EvidenceRecord).count() == 0
        result = process_batch(db, *fixture_records(), workspace_id="one")
        assert result.id == batch_id and result.status == "COMPLETED"
        events = get_batch_audit_trail(db, batch_id)
        assert [e.sequence_number for e in events] == list(range(1, len(events) + 1))


def test_postgres_migrations_preserve_history_and_backfill(pg):
    from alembic import command
    from alembic.config import Config
    engine, _ = pg
    config = Config("backend/alembic.ini")
    with engine.begin() as conn:
        Base.metadata.drop_all(conn)
        config.attributes["connection"] = conn
        command.upgrade(config, "b8fdedb0fbb5")
        conn.execute(text("INSERT INTO batches (id,status,batch_hash) VALUES ('b','COMPLETED','h')"))
        conn.execute(text("INSERT INTO source_records (id,batch_id,record_type,public_id,raw_data) "
                          "VALUES ('l','b','LEDGER','l','{}')"))
        command.upgrade(config, "c41d8e9a1201")
        conn.execute(text("INSERT INTO audit_events (event_id,entity_type,entity_id,event_type,actor_type,payload) "
                          "VALUES ('z','BATCH','b','BATCH_CREATED','SYSTEM','{}'), "
                          "('a','BATCH','b','BATCH_COMPLETED','SYSTEM','{}'), "
                          "('orphan','BATCH','missing','OLD','SYSTEM','{}')"))
        command.upgrade(config, "head")
        rows = conn.execute(text("SELECT event_id,sequence_number FROM audit_events ORDER BY id")).all()
        assert rows == [("z", 1), ("a", 2), ("orphan", None)]
        assert conn.execute(text("SELECT workspace_id,audit_sequence FROM batches")).one() == ("legacy", 2)
        assert conn.execute(text("SELECT id,batch_id FROM source_records")).one() == ("l", "b")
        command.downgrade(config, "c41d8e9a1201")
        assert conn.execute(text("SELECT event_id,payload FROM audit_events ORDER BY id")).all() == [
            ("z", {}), ("a", {}), ("orphan", {})]
        command.upgrade(config, "head")
        assert conn.execute(text("SELECT event_id,sequence_number FROM audit_events ORDER BY id")).all() == rows


def test_production_startup_requires_migration_head(pg, monkeypatch):
    from alembic import command
    from alembic.config import Config
    import backend.app.db as db_module
    engine, _ = pg
    url = engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(db_module, "DATABASE_URL", url)
    monkeypatch.setattr(db_module, "engine", engine)
    with pytest.raises(RuntimeError, match="migrations"):
        db_module.init_db()
    config = Config("backend/alembic.ini")
    with engine.begin() as conn:
        Base.metadata.drop_all(conn)
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    db_module.init_db()


def test_demo_processing_lock_and_concurrent_sessions(pg):
    from backend.app.demo_sessions import processing_slot, DemoSession
    from fastapi import HTTPException
    _, factory = pg
    with factory() as first, factory() as second:
        with processing_slot(first):
            with pytest.raises(HTTPException) as exc:
                with processing_slot(second):
                    pass
            assert exc.value.status_code == 429
            second.rollback()
        first.commit()
        with processing_slot(second):
            second.commit()
    def start():
        client = TestClient(app)
        try:
            return client.post("/auth/demo", headers={"Origin": "http://localhost:3000"}).status_code
        finally:
            client.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: start(), range(2))) == [200, 200]
    with factory() as db:
        assert db.query(DemoSession).count() == 2
