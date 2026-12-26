"""Database-coordinated demo lifecycle and online processing bounds."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock

from fastapi import HTTPException
from sqlalchemy import Column, String, DateTime, select, text, delete
from backend.app.db import Base

SHOWCASE_WORKSPACE = "showcase-v1"
SESSION_LIMIT = 4
SESSION_SECONDS = 3600
DEMO_BATCH_LIMIT = 1
DEMO_CANDIDATE_LIMIT = 5000
DEMO_DATABASE_STOP_BYTES = 700_000_000
ONLINE_LEDGER_LIMIT = 250
ONLINE_SETTLEMENT_LIMIT = 300
DATE_WINDOW_RECORD_LIMIT = 48
COMBINATION_WORK_LIMIT = 500_000
PROCESS_LOCK = 728491301
REGISTRY_LOCK = 728491302
_sqlite_lock = Lock()
_sqlite_registry_lock = Lock()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DemoSession(Base):
    __tablename__ = "demo_sessions"
    workspace_id = Column(String, primary_key=True)
    subject = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


def _lock(db, key):
    if db.get_bind().dialect.name == "postgresql":
        return bool(db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}))
    # SQLite is supported for local tests only. Production requires PostgreSQL.
    return True


def _registry_lock(db):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REGISTRY_LOCK})


@contextmanager
def processing_slot(db):
    local = db.get_bind().dialect.name != "postgresql"
    acquired = not local or _sqlite_lock.acquire(blocking=False)
    if not acquired:
        raise HTTPException(429, "Reconciliation is busy. Retry shortly.", headers={"Retry-After": "10"})
    try:
        if not _lock(db, PROCESS_LOCK):
            raise HTTPException(429, "Reconciliation is busy. Retry shortly.", headers={"Retry-After": "10"})
        yield
    finally:
        if local:
            _sqlite_lock.release()


def validate_online_records(ledger, settlement):
    if len(ledger) > ONLINE_LEDGER_LIMIT or len(settlement) > ONLINE_SETTLEMENT_LIMIT:
        raise HTTPException(413, "Online runs support up to 250 ledger and 300 settlement records")
    # Bound dense date windows before the unchanged structural candidate generator runs.
    from datetime import date
    from ml.candidate_generation.blocking_v2_reference import DATE_WINDOW_DAYS
    dates = []
    for records in (ledger, settlement):
        try:
            days = sorted(date.fromisoformat(r["txn_date"][:10]).toordinal() for r in records)
        except (ValueError, TypeError, KeyError):
            raise HTTPException(400, "Dates must use YYYY-MM-DD")
        dates.append(days)
        left = 0
        for right, day in enumerate(days):
            while day - days[left] > 2 * DATE_WINDOW_DAYS:
                left += 1
            if right - left + 1 > DATE_WINDOW_RECORD_LIMIT:
                raise HTTPException(413, "Too many records in one date window. Split the batch.")
    # Upper bound the structural combinations before amount filtering.
    from bisect import bisect_left, bisect_right
    from math import comb
    ledger_days, settlement_days = dates
    work = 0
    for targets, members, direction in ((settlement_days, ledger_days, -1), (ledger_days, settlement_days, 1)):
        for day in targets:
            low, high = (day - DATE_WINDOW_DAYS, day) if direction < 0 else (day, day + DATE_WINDOW_DAYS)
            n = bisect_right(members, high) - bisect_left(members, low)
            work += comb(n, 2) + comb(n, 3)
            if work > COMBINATION_WORK_LIMIT:
                raise HTTPException(413, "Candidate work limit exceeded. Split the batch.")


def active_demo(db, workspace, subject):
    row = db.get(DemoSession, workspace)
    return row is not None and row.subject == subject and row.expires_at > now()


def read_workspaces(principal):
    return [principal.workspace_id, SHOWCASE_WORKSPACE] if principal.demo else [principal.workspace_id]


def cleanup_expired(db):
    """Delete only registered expired demo workspaces, in FK dependency order."""
    from backend.app.models import batch, decision, evidence, review, exception, audit, source_record
    if not _lock(db, PROCESS_LOCK):
        db.rollback()
        return 0
    _registry_lock(db)
    expired = list(db.scalars(select(DemoSession.workspace_id).where(DemoSession.expires_at <= now())))
    # Registry entries are server-issued and namespaced. Never touch the showcase.
    expired = [w for w in expired if w.startswith("demo-") and w != SHOWCASE_WORKSPACE]
    if expired:
        batches = select(batch.Batch.id).where(batch.Batch.workspace_id.in_(expired))
        decisions = select(decision.ReconciliationDecision.id).where(decision.ReconciliationDecision.batch_id.in_(batches))
        for model in (evidence.EvidenceRecord, review.ReviewTask, exception.ExceptionRecord):
            db.execute(delete(model).where(model.decision_id.in_(decisions)))
        db.execute(delete(audit.AuditEvent).where(audit.AuditEvent.batch_id.in_(batches)))
        db.execute(delete(decision.ReconciliationDecision).where(decision.ReconciliationDecision.batch_id.in_(batches)))
        db.execute(delete(source_record.SourceRecord).where(source_record.SourceRecord.batch_id.in_(batches)))
        db.execute(delete(batch.Batch).where(batch.Batch.workspace_id.in_(expired)))
        db.execute(delete(DemoSession).where(DemoSession.workspace_id.in_(expired)))
    db.commit()
    return len(expired)


def create_demo(db, workspace, subject):
    cleanup_expired(db)
    local = db.get_bind().dialect.name != "postgresql"
    if local:
        _sqlite_registry_lock.acquire()
    try:
        _registry_lock(db)
        count = len(list(db.scalars(select(DemoSession.workspace_id))))
        if count >= SESSION_LIMIT:
            raise HTTPException(429, "Demo capacity reached. Try again later.", headers={"Retry-After": "60"})
        db.add(DemoSession(workspace_id=workspace, subject=subject, expires_at=now() + timedelta(seconds=SESSION_SECONDS)))
        db.commit()
    finally:
        if local:
            _sqlite_registry_lock.release()


@contextmanager
def online_run(db, principal, ledger, settlement):
    validate_online_records(ledger, settlement)
    with processing_slot(db):
        check_demo_capacity(db, principal)
        yield


def check_demo_capacity(db, principal):
    if principal.demo:
        if not active_demo(db, principal.workspace_id, principal.subject):
            raise HTTPException(401, "Demo session expired")
        from backend.app.models.batch import Batch
        count = db.query(Batch).filter(Batch.workspace_id == principal.workspace_id).count()
        if count >= DEMO_BATCH_LIMIT:
            raise HTTPException(429, "Demo batch limit reached. Explore the showcase or start a new session.")
        if db.get_bind().dialect.name == "postgresql":
            size = db.scalar(text("SELECT pg_database_size(current_database())"))
            if size >= DEMO_DATABASE_STOP_BYTES:
                raise HTTPException(503, "Demo storage is temporarily at capacity.")


if __name__ == "__main__":
    import os
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        raise SystemExit("Set DATABASE_URL to the migrated PostgreSQL database")
    from backend.app.db import SessionLocal
    with SessionLocal() as session:
        print("Expired demo workspaces removed:", cleanup_expired(session))
