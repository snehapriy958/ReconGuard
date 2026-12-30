import os
from datetime import timedelta
import hashlib
import json

os.environ.setdefault("RECONLENS_TEST_SQLITE", "1")

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.main import app
from backend.app.db import Base, get_db
from backend.app.demo_sessions import (DemoSession, SHOWCASE_WORKSPACE, cleanup_expired, now,
                                      online_run, processing_slot, validate_online_records)
from backend.app.models.batch import Batch
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.review import ReviewTask
from backend.app.models.audit import AuditEvent
from backend.app.security import Principal, issue_token
from backend.app.seed_showcase import showcase_records

ORIGIN = {"Origin": "http://localhost:3000"}


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    def dependency():
        with make() as db:
            yield db
    app.dependency_overrides[get_db] = dependency
    yield make
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def add_showcase(db):
    db.add(Batch(id="shared", workspace_id=SHOWCASE_WORKSPACE, batch_hash="shared", status="COMPLETED"))
    for i in range(5):
        db.add(ReconciliationDecision(id=f"d{i}", batch_id="shared", ledger_record_ids=[f"L{i}"],
            settlement_record_ids=[f"S{i}"], relationship_type="one_to_one", raw_probability=.5,
            calibrated_probability=.5, high_threshold=.9, low_threshold=.2, decision="NEEDS_REVIEW",
            workflow_state="NEEDS_REVIEW", risk_flags=[]))
        db.add(ReviewTask(id=f"r{i}", decision_id=f"d{i}", status="OPEN", relationship_type="one_to_one",
                          calibrated_probability=.5, risk_flags=[]))
    db.commit()


def test_shared_read_only_pagination_and_expiration(factory):
    with factory() as db:
        add_showcase(db)
    with TestClient(app) as a, TestClient(app) as b:
        assert a.post("/auth/demo", headers=ORIGIN).status_code == 200
        assert b.post("/auth/demo", headers=ORIGIN).status_code == 200
        assert a.get("/batches/shared").json()["read_only"] is True
        assert b.get("/batches/shared").status_code == 200
        first = a.get("/batches/shared/decisions?limit=2").json()
        second = a.get("/batches/shared/decisions?limit=2&offset=2").json()
        assert first["page"]["total"] == 5
        assert len({d["decision_id"] for d in first["decisions"] + second["decisions"]}) == 4
        assert len(a.get("/batches/shared/decisions?search=L3").json()["decisions"]) == 1
        assert a.get("/batches/shared/decisions?limit=101").status_code == 422
        assert a.get("/reviews/r0").json()["read_only"] is True
        assert a.post("/reviews/r0/approve", headers=ORIGIN, json={}).status_code == 404
        token = issue_token(Principal("other", "other", "reviewer"))
        assert a.get("/batches/shared", headers={"Authorization": "Bearer " + token}).status_code == 404
        with factory() as db:
            rows = db.query(DemoSession).all()
            assert len(rows) == 2
            rows[0].expires_at = now() - timedelta(seconds=1)
            expired = rows[0].workspace_id
            db.add(Batch(id="owned", workspace_id=expired, batch_hash="owned", status="COMPLETED"))
            db.commit()
            assert cleanup_expired(db) == 1
            assert db.get(Batch, "owned") is None
            assert db.get(Batch, "shared") is not None
        statuses = [c.get("/auth/session").json()["authenticated"] for c in (a, b)]
        assert sorted(statuses) == [False, True]


def test_dataset_reproducibility_and_online_bounds():
    a = showcase_records(250)
    b = showcase_records(250)
    assert hashlib.sha256(json.dumps(a, sort_keys=True).encode()).digest() == hashlib.sha256(json.dumps(b, sort_keys=True).encode()).digest()
    assert len(a[0]) == 250
    validate_online_records(*a)
    with pytest.raises(HTTPException) as exc:
        validate_online_records(a[0] * 2, a[1])
    assert exc.value.status_code == 413
    with pytest.raises(HTTPException):
        validate_online_records([dict(a[0][0])] * 49, [])
    with pytest.raises(HTTPException, match="Candidate work limit"):
        validate_online_records([dict(a[0][0])] * 48, [dict(a[0][0])] * 48)
    assert len({r["settlement_id"] for r in a[1]}) == len(a[1])


def test_runtime_demo_uses_deterministic_fictional_merchants():
    a = showcase_records(250, fictional_merchants=True)
    assert a == showcase_records(250, fictional_merchants=True)
    validate_online_records(*a)
    assert all(row["vendor_name"].lower().startswith("synthetic ") for rows in a for row in rows)
    assert a != showcase_records(250)
    assert any(r["settlement_id"].startswith("STL-DEMO-DUP") for r in a[1])


def test_processing_slot_releases_after_failure(factory):
    with factory() as db:
        with pytest.raises(ValueError):
            with processing_slot(db):
                raise ValueError("failure")
        with processing_slot(db):
            pass


def test_logout_revokes_demo_and_preserves_showcase(factory):
    with factory() as db:
        add_showcase(db)
    with TestClient(app) as client:
        assert client.post("/auth/demo", headers=ORIGIN).status_code == 200
        cookie = client.cookies.get("rg_session")
        assert client.post("/auth/logout", headers=ORIGIN).status_code == 200
        assert client.get("/batches", headers={"Cookie": "rg_session=" + cookie}).status_code == 401
    with factory() as db:
        assert db.query(DemoSession).count() == 0
        assert db.get(Batch, "shared") is not None


def test_new_demo_session_cleans_expired_workspace_without_touching_showcase(factory):
    with factory() as db:
        add_showcase(db)
        db.add(DemoSession(workspace_id="demo-expired", subject="expired",
                           expires_at=now() - timedelta(seconds=1)))
        db.add(Batch(id="expired-batch", workspace_id="demo-expired", batch_hash="expired", status="COMPLETED"))
        db.commit()
    with TestClient(app) as client:
        assert client.post("/auth/demo", headers=ORIGIN).status_code == 200
    with factory() as db:
        assert db.get(DemoSession, "demo-expired") is None
        assert db.get(Batch, "expired-batch") is None
        assert db.get(Batch, "shared") is not None
        assert db.query(DemoSession).count() == 1
