import os

os.environ["RECONLENS_TEST_SQLITE"] = "1"

from datetime import datetime, timezone

import pytest
from sqlalchemy import event

from backend.app.bulk_persistence import bulk_insert_rows
from backend.app.db import Base, SessionLocal, engine
from backend.app.models.audit import AuditEvent
from backend.app.models.batch import Batch
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.evidence import EvidenceRecord
from backend.app.models.exception import ExceptionRecord
from backend.app.models.review import ReviewTask
from backend.app.models.source_record import SourceRecord
from backend.app.pipeline import process_batch


@pytest.fixture()
def db():
    from backend.app import models as _models  # noqa: F401
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def test_bulk_insert_rows_chunks_without_reordering(db):
    rows = [
        {"event_id": f"EVT-bulk-{i}", "entity_type": "BATCH", "entity_id": "b",
         "event_type": f"E{i}", "actor_type": "SYSTEM", "timestamp": datetime.now(timezone.utc)}
        for i in range(5)
    ]
    executions = []
    def capture_insert(conn, cursor, statement, parameters, context, executemany):
        if "audit_events" in statement.lower():
            executions.append((executemany, len(parameters) if executemany else 1))
    event.listen(engine, "before_cursor_execute", capture_insert)
    try:
        assert bulk_insert_rows(db, AuditEvent, rows, chunk_size=2) == 3
    finally:
        event.remove(engine, "before_cursor_execute", capture_insert)
    assert len(executions) == 3
    assert [is_many for is_many, _ in executions] == [True, True, False], executions
    assert [n for _, n in executions] == [2, 2, 1]
    db.commit()
    stored = db.query(AuditEvent).order_by(AuditEvent.id).all()
    assert [row.event_type for row in stored] == [f"E{i}" for i in range(5)]
    assert [row.event_id for row in stored] == [row["event_id"] for row in rows]


def test_process_batch_persists_one_transaction_and_ordered_audit(db):
    commit_count = 0

    def counted_commit(session, transaction):
        nonlocal commit_count
        if transaction.parent is None:
            commit_count += 1

    event.listen(db, "after_transaction_end", counted_commit)
    ledger = [{"ledger_id": "BULK-L1", "vendor_name": "Example", "amount": 120.0,
               "txn_date": "2026-05-01", "reference_id": "BULK-REF", "description": "invoice"}]
    settlement = [{"settlement_id": "BULK-S1", "vendor_name": "Example", "amount": 120.0,
                   "txn_date": "2026-05-01", "reference_id": "BULK-REF", "description": "invoice"}]
    batch = process_batch(db, ledger, settlement)

    assert batch.status == "COMPLETED"
    assert commit_count == 1
    decisions = db.query(ReconciliationDecision).filter_by(batch_id=batch.id).all()
    decision_ids = {row.id for row in decisions}
    evidence = db.query(EvidenceRecord).filter(EvidenceRecord.decision_id.in_(decision_ids)).all()
    reviews = db.query(ReviewTask).filter(ReviewTask.decision_id.in_(decision_ids)).all()
    exceptions = db.query(ExceptionRecord).filter(ExceptionRecord.decision_id.in_(decision_ids)).all()
    assert decisions
    assert len(evidence) == 5 * len(decisions)
    assert all(row.decision_id in decision_ids for row in reviews + exceptions)
    assert db.query(SourceRecord).filter_by(batch_id=batch.id).count() == 2

    events = db.query(AuditEvent).filter(
        (AuditEvent.entity_id == batch.id) | AuditEvent.entity_id.in_(decision_ids)
    ).order_by(AuditEvent.id).all()
    assert len({row.event_id for row in events}) == len(events)
    assert [row.event_type for row in events[:2]] == ["BATCH_CREATED", "PROCESSING_STARTED"]
    for decision_id in decision_ids:
        decision_events = [row.event_type for row in events if row.entity_id == decision_id]
        assert decision_events[0] == "MODEL_EVALUATED"
        expected = next(row.decision for row in decisions if row.id == decision_id)
        terminal_event = {"HIGH_CONFIDENCE_MATCH": "AUTO_MATCH_CREATED",
                          "NEEDS_REVIEW": "REVIEW_TASK_CREATED",
                          "LIKELY_NO_MATCH": "EXCEPTION_CREATED"}[expected]
        assert decision_events[1] == terminal_event
    assert events[-1].event_type == "BATCH_COMPLETED"
    assert all(events[i].timestamp <= events[i + 1].timestamp for i in range(len(events) - 1))
