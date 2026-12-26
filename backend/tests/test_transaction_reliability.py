import os

os.environ.setdefault("RECONLENS_TEST_SQLITE", "1")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db import Base
from backend.app.models.audit import AuditEvent
from backend.app.models.batch import Batch
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.evidence import EvidenceRecord
from backend.app.models.review import ReviewTask
from backend.app.models.exception import ExceptionRecord
from backend.app.models.source_record import SourceRecord
from backend.app.pipeline import process_batch
from backend.app.audit import get_batch_audit_trail


def fixture_records():
    ledger = [
        {"ledger_id": "L1", "vendor_name": "Acme Supplies", "amount": 100.0,
         "txn_date": "2026-01-01", "reference_id": "INV1", "description": "supplies"},
        {"ledger_id": "L2", "vendor_name": "Northwind", "amount": 250.0,
         "txn_date": "2026-01-02", "reference_id": "INV2", "description": "services"},
    ]
    settlement = [
        {"settlement_id": "S1", "vendor_name": "Acme Supplies", "amount": 100.0,
         "txn_date": "2026-01-01", "reference_id": "INV1", "description": "supplies"},
        {"settlement_id": "S2", "vendor_name": "Northwind", "amount": 249.0,
         "txn_date": "2026-01-03", "reference_id": "INV2", "description": "services"},
    ]
    return ledger, settlement


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def assert_contiguous(db, batch_id):
    events = get_batch_audit_trail(db, batch_id)
    assert [e.sequence_number for e in events] == list(range(1, len(events) + 1))
    assert db.get(Batch, batch_id).audit_sequence == len(events)
    return events


@pytest.mark.parametrize("failure", ["evidence", "audit"])
def test_failed_writes_are_atomic_and_retry_recovers(db, monkeypatch, failure):
    import backend.app.pipeline as pipeline
    import backend.app.audit as audit
    module = pipeline if failure == "evidence" else audit
    original = module.bulk_insert_rows
    failed_once = False

    def injected(session, model, rows, **kwargs):
        nonlocal failed_once
        if model is (EvidenceRecord if failure == "evidence" else AuditEvent) and not failed_once:
            failed_once = True
            # Exercise rollback after an actual write.
            original(session, model, rows[:1], **kwargs)
            raise RuntimeError("injected write failure with sensitive details")
        return original(session, model, rows, **kwargs)

    monkeypatch.setattr(module, "bulk_insert_rows", injected)
    batch = process_batch(db, *fixture_records(), workspace_id="one")
    assert batch.status == "FAILED"
    assert "sensitive" not in batch.failure_reason
    batch_id = batch.id
    for model in (SourceRecord, ReconciliationDecision, EvidenceRecord, ReviewTask, ExceptionRecord):
        assert db.query(model).count() == 0
    events = assert_contiguous(db, batch_id)
    assert events[-1].event_type == "PROCESSING_FAILED"
    assert not any(e.event_type == "BATCH_COMPLETED" for e in events)
    retried = process_batch(db, *fixture_records(), workspace_id="one")
    assert retried.id == batch_id and retried.status == "COMPLETED"
    assert process_batch(db, *fixture_records(), workspace_id="one").id == batch_id
    assert db.query(Batch).count() == 1
    assert db.query(SourceRecord).count() == 4
    assert db.query(ReconciliationDecision).count() > 0
    events = assert_contiguous(db, batch_id)
    assert "BATCH_RETRY_STARTED" in [e.event_type for e in events]
    assert events[-1].event_type == "DUPLICATE_SUBMISSION_DETECTED"


def test_failure_recording_failure_rolls_back_claim(db, monkeypatch):
    import backend.app.audit as audit
    original = audit.bulk_insert_rows
    monkeypatch.setattr(audit, "bulk_insert_rows", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit down")))
    with pytest.raises(RuntimeError, match="audit down"):
        process_batch(db, *fixture_records())
    assert db.query(Batch).count() == 0
    assert db.query(ReconciliationDecision).count() == 0
    monkeypatch.setattr(audit, "bulk_insert_rows", original)
    assert process_batch(db, *fixture_records()).status == "COMPLETED"


@pytest.mark.parametrize(("size", "expected"), [
    (1, "ed207cd27a6c2f259e26b87acace67c6c9deccef89d968cdc8078475a490a472"),
    (2, "c88b2f80c11a4da1eb12455724e305293665cd3eeb4e0d52a818fd6ebebffd5d"),
])
def test_canonical_decision_parity(db, size, expected):
    from benchmarks.systems import decision_hash
    ledger, settlement = fixture_records()
    batch = process_batch(db, ledger[:size], settlement[:size])
    assert batch.status == "COMPLETED"
    assert decision_hash(db, batch.id) == expected


def test_sequence_constraint_and_rollback_leave_no_gap(db):
    from backend.app.audit import reserve_sequences
    batch = process_batch(db, *fixture_records())
    batch_id = batch.id
    before = len(assert_contiguous(db, batch_id))
    assert reserve_sequences(db, batch_id, 2).start == before + 1
    db.add(AuditEvent(batch_id=batch_id, sequence_number=1, entity_type="BATCH",
                      entity_id=batch_id, event_type="DUPLICATE", actor_type="SYSTEM"))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    assert len(assert_contiguous(db, batch_id)) == before


def test_review_audit_failure_rolls_back_resolution(db, monkeypatch):
    import backend.app.review_actions as actions
    db.add(Batch(id="b", workspace_id="one", batch_hash="h", status="COMPLETED"))
    db.add(ReconciliationDecision(
        id="d", batch_id="b", ledger_record_ids=["l"], settlement_record_ids=["s"],
        relationship_type="one_to_one", raw_probability=.5, calibrated_probability=.5,
        high_threshold=.9, low_threshold=.2, decision="NEEDS_REVIEW", workflow_state="NEEDS_REVIEW",
        risk_flags=[]))
    db.add(ReviewTask(id="r", decision_id="d", status="OPEN", relationship_type="one_to_one",
                      calibrated_probability=.5, risk_flags=[]))
    db.commit()
    original = actions.record_event

    def fail_after_insert(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("audit failure")

    monkeypatch.setattr(actions, "record_event", fail_after_insert)
    with pytest.raises(RuntimeError, match="audit failure"):
        actions.approve_review(db, "r", "alice")
    assert db.get(ReviewTask, "r").status == "OPEN"
    assert db.get(ReconciliationDecision, "d").workflow_state == "NEEDS_REVIEW"
    assert db.get(Batch, "b").audit_sequence == 0
    assert get_batch_audit_trail(db, "b") == []
    monkeypatch.setattr(actions, "record_event", original)
    actions.reject_review(db, "r", "bob")
    assert assert_contiguous(db, "b")[0].actor_id == "bob"
