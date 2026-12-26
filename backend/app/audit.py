"""Append-only audit events with transaction-scoped batch ordering.

Historical sequences are backfilled in stored row-ID order. They cannot
recover the original causal order. New batch events use a locked counter.
"""
from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.app.models.audit import AuditEvent, _uid as _new_event_id
from backend.app.models.batch import Batch
from backend.app.bulk_persistence import bulk_insert_rows


def reserve_sequences(db: Session, batch_id: str, count: int) -> range:
    if count < 1:
        raise ValueError("count must be positive")
    end = db.execute(
        update(Batch).where(Batch.id == batch_id)
        .values(audit_sequence=Batch.audit_sequence + count)
        .returning(Batch.audit_sequence)
        .execution_options(synchronize_session=False)
    ).scalar_one()
    return range(end - count + 1, end + 1)


def insert_batch_events(db: Session, batch_id: str, rows: list[dict], *, stage_timings=None):
    if not rows:
        return
    sequences = reserve_sequences(db, batch_id, len(rows))
    scoped = [dict(row, batch_id=batch_id, sequence_number=seq) for row, seq in zip(rows, sequences)]
    bulk_insert_rows(db, AuditEvent, scoped, stage_timings=stage_timings)


def record_event(
    db: Session, entity_type: str, entity_id: str, event_type: str,
    actor_type: str, actor_id: str | None = None,
    previous_state: str | None = None, new_state: str | None = None,
    payload: dict | None = None, flush: bool = True,
    event_sink: list[dict] | None = None, batch_id: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        entity_type=entity_type, entity_id=entity_id, event_type=event_type,
        actor_type=actor_type, actor_id=actor_id,
        previous_state=previous_state, new_state=new_state, payload=payload,
        event_id=_new_event_id(), timestamp=datetime.now(timezone.utc),
    )
    if event_sink is not None:
        event_sink.append({
            "event_id": event.event_id, "entity_type": entity_type, "entity_id": entity_id,
            "event_type": event_type, "actor_type": actor_type, "actor_id": actor_id,
            "previous_state": previous_state, "new_state": new_state,
            "payload": payload, "timestamp": event.timestamp,
        })
    else:
        if batch_id is None:
            raise ValueError("A batch_id is required for persisted audit events")
        event.batch_id = batch_id
        event.sequence_number = reserve_sequences(db, batch_id, 1).start
        db.add(event)
        if flush:
            db.flush()
    return event


def get_audit_trail(db: Session, entity_type: str, entity_id: str) -> list[AuditEvent]:
    return (db.query(AuditEvent)
            .filter(AuditEvent.entity_type == entity_type, AuditEvent.entity_id == entity_id)
            .order_by(AuditEvent.sequence_number.asc().nulls_last(), AuditEvent.id.asc()).all())


def get_batch_audit_trail(db: Session, batch_id: str) -> list[AuditEvent]:
    """Complete stream including decision and review events."""
    return (db.query(AuditEvent).filter(AuditEvent.batch_id == batch_id)
            .order_by(AuditEvent.sequence_number).all())


def get_decision_audit_trail(db: Session, decision_id: str, review_id: str | None) -> list[AuditEvent]:
    events = get_audit_trail(db, "DECISION", decision_id)
    if review_id:
        events += get_audit_trail(db, "REVIEW", review_id)
    events.sort(key=lambda e: (e.sequence_number is None, e.sequence_number or 0, e.id))
    return events
