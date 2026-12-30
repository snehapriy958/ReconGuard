import os
from types import SimpleNamespace

os.environ["RECONLENS_TEST_SQLITE"] = "1"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.main import app
from backend.app.db import Base, get_db
from backend.app.models.audit import AuditEvent
from backend.app.models.batch import Batch
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.exception import ExceptionRecord
from backend.app.models.review import ReviewTask
from backend.app.models.source_record import SourceRecord
from backend.app.security import (
    Principal, issue_token, verify_token, MAX_FILE_BYTES, MAX_ROWS, MAX_JSON_BYTES,
)
from backend.app.csv_validator import validate_and_parse_csv


def credentials(workspace="a", subject="alice", role="reviewer"):
    return {"Authorization": "Bearer " + issue_token(Principal(workspace, subject, role))}


def test_locked_staging_requires_proxy_key_and_application_identity(client, monkeypatch):
    c, _ = client
    secret = "s" * 64
    monkeypatch.setenv("RECONGUARD_STAGING_LOCK", "1")
    monkeypatch.setenv("RECONGUARD_STAGING_GATE_SECRET", secret)
    monkeypatch.setenv("RECONGUARD_DEMO_ENABLED", "0")
    assert c.get("/health").status_code == 200
    assert c.get("/ready").status_code == 403
    assert c.get("/docs").status_code == 403
    assert c.get("/batches", headers=credentials()).status_code == 403
    assert c.get("/batches", headers={"X-ReconGuard-Staging-Key": "wrong"}).status_code == 403
    gate = {"X-ReconGuard-Staging-Key": secret}
    assert c.get("/batches", headers=gate).status_code == 401
    assert c.get("/batches", headers={**gate, **credentials()}).status_code == 200
    assert c.post("/auth/demo", headers=gate).status_code == 404
    monkeypatch.delenv("RECONGUARD_STAGING_GATE_SECRET")
    assert c.get("/batches", headers=gate).status_code == 503


def test_staging_configuration_fails_closed(monkeypatch):
    from backend.app.security import validate_staging_configuration
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.setenv("RECONGUARD_STAGING_LOCK", "1")
    monkeypatch.setenv("RECONGUARD_STAGING_GATE_SECRET", "short")
    monkeypatch.setenv("RECONGUARD_DEMO_ENABLED", "0")
    with pytest.raises(RuntimeError, match="gate secret"):
        validate_staging_configuration()
    monkeypatch.setenv("RECONGUARD_STAGING_GATE_SECRET", "s" * 64)
    monkeypatch.setenv("RECONGUARD_DEMO_ENABLED", "1")
    with pytest.raises(RuntimeError, match="Anonymous demo"):
        validate_staging_configuration()
    monkeypatch.setenv("RECONGUARD_DEMO_ENABLED", "0")
    validate_staging_configuration()
    monkeypatch.setenv("RECONGUARD_STAGING_LOCK", "0")
    with pytest.raises(RuntimeError, match="configuration"):
        validate_staging_configuration()


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Batch(id="b1", workspace_id="a", batch_hash="hash", status="COMPLETED"))
    session.add(ReconciliationDecision(
        id="d1", batch_id="b1", ledger_record_ids=["l1"], settlement_record_ids=["s1"],
        relationship_type="one_to_one", raw_probability=.5, calibrated_probability=.5,
        high_threshold=.9, low_threshold=.2, decision="NEEDS_REVIEW", workflow_state="NEEDS_REVIEW",
        risk_flags=[],
    ))
    session.add(ReviewTask(id="r1", decision_id="d1", status="OPEN",
                           relationship_type="one_to_one", calibrated_probability=.5, risk_flags=[]))
    session.add(ExceptionRecord(id="e1", decision_id="d1", category="LOW_MATCH_CONFIDENCE", reason="test"))
    session.add_all([
        SourceRecord(id="l1", batch_id="b1", record_type="LEDGER", public_id="l1", raw_data={}),
        SourceRecord(id="s1", batch_id="b1", record_type="SETTLEMENT", public_id="s1", raw_data={}),
        AuditEvent(entity_type="BATCH", entity_id="b1", event_type="BATCH_CREATED", actor_type="SYSTEM"),
    ])
    session.commit()
    app.dependency_overrides[get_db] = lambda: session
    try:
        with TestClient(app) as c:
            yield c, session
    finally:
        app.dependency_overrides.clear()
        session.close()
        engine.dispose()


def test_authentication_required_and_tampering_rejected(client):
    c, _ = client
    assert c.get("/health").status_code == 200
    assert c.get("/batches").status_code == 401
    token = credentials()["Authorization"]
    assert c.get("/batches", headers={"Authorization": token + "x"}).status_code == 401
    assert c.get("/batches", headers={"Authorization": "Basic abc"}).status_code == 401
    assert c.get("/batches", headers=credentials()).status_code == 200


def test_decision_filters_apply_before_pagination_and_remain_workspace_scoped(client):
    c, db = client
    for index, flags, relationship, outcome in [
        (2, [], "one_to_one", "NEEDS_REVIEW"),
        (3, ["AMOUNT_MISMATCH"], "one_to_many", "LIKELY_NO_MATCH"),
        (4, ["AMOUNT_MISMATCH"], "one_to_many", "NEEDS_REVIEW"),
    ]:
        db.add(ReconciliationDecision(
            id=f"d{index}", batch_id="b1", ledger_record_ids=[f"l{index}"],
            settlement_record_ids=[f"s{index}"], relationship_type=relationship,
            raw_probability=.5, calibrated_probability=.5, high_threshold=.9, low_threshold=.2,
            decision=outcome, workflow_state="NEEDS_REVIEW", risk_flags=flags,
        ))
    db.commit()
    params = {"decision": "NEEDS_REVIEW", "relationship": "one_to_many", "risk": "flagged", "limit": 1}
    response = c.get("/batches/b1/decisions", params=params, headers=credentials())
    assert response.status_code == 200
    assert response.json()["page"]["total"] == 1
    assert [d["decision_id"] for d in response.json()["decisions"]] == ["d4"]
    assert c.get("/batches/b1/decisions", params={"risk": "none"}, headers=credentials()).json()["page"]["total"] == 2
    assert c.get("/batches/b1/decisions", params=params, headers=credentials("other")).status_code == 404
    assert c.get("/batches/b1/decisions", params={"risk": "invalid"}, headers=credentials()).status_code == 422


def test_reconciled_source_counts_are_distinct_and_exclude_unresolved(client):
    c, db = client
    original = db.query(ReconciliationDecision).filter_by(id="d1").one()
    original.workflow_state = "AUTO_MATCHED"
    for identifier, state, lids, sids in [
        ("d2", "APPROVED_BY_REVIEWER", ["l1", "l2"], ["s2"]),
        ("d3", "NEEDS_REVIEW", ["l3"], ["s3"]),
    ]:
        db.add(ReconciliationDecision(id=identifier, batch_id="b1", ledger_record_ids=lids,
            settlement_record_ids=sids, relationship_type="many_to_one", raw_probability=.5,
            calibrated_probability=.5, high_threshold=.9, low_threshold=.2,
            decision="NEEDS_REVIEW", workflow_state=state, risk_flags=[]))
    db.commit()
    assert c.get("/batches/b1", headers=credentials()).json()["reconciled_source_records"] == {"ledger": 2, "settlement": 2}


def test_expired_token_rejected(monkeypatch):
    import backend.app.security as security
    token = issue_token(Principal("a", "alice", "reviewer"), ttl=1)
    monkeypatch.setattr(security, "time", SimpleNamespace(time=lambda: 10**12))
    with pytest.raises(Exception) as error:
        verify_token(token)
    assert error.value.status_code == 401


@pytest.mark.parametrize("path", [
    "/batches/b1", "/batches/b1/decisions", "/batches/b1/audit", "/batches/b1/export/matched",
    "/batches/b1/export/exceptions", "/batches/b1/export/statement",
    "/decisions/d1", "/decisions/d1/audit", "/reviews/r1", "/exceptions/e1",
    "/audit/batch/b1", "/audit/decision/d1", "/audit/review/r1", "/audit/exception/e1",
])
def test_cross_workspace_resource_access_is_hidden(client, path):
    c, _ = client
    assert c.get(path, headers=credentials("b", "bob")).status_code == 404


def test_lists_and_portfolio_are_scoped(client):
    c, _ = client
    headers = credentials("b", "bob")
    assert c.get("/batches", headers=headers).json()["batches"] == []
    assert c.get("/reviews", headers=headers).json()["reviews"] == []
    assert c.get("/exceptions", headers=headers).json()["exceptions"] == []
    assert c.get("/analytics/portfolio", headers=headers).json()["total_batches"]["total"] == 0


def test_reviewer_cannot_impersonate_or_cross_workspace(client):
    c, db = client
    assert c.post("/reviews/r1/approve", headers=credentials("b"), json={}).status_code == 404
    assert c.post("/reviews/r1/approve", headers=credentials(role="viewer"), json={}).status_code == 403
    assert c.post("/reviews/r1/approve", headers=credentials(), json={"reviewer_id": "mallory"}).status_code == 403
    response = c.post("/reviews/r1/reject", headers=credentials(), json={"comment": "checked"})
    assert response.status_code == 200
    assert db.get(ReviewTask, "r1").assigned_reviewer == "alice"
    event = db.query(AuditEvent).filter_by(entity_type="REVIEW", entity_id="r1").one()
    assert event.actor_id == "alice"


def test_demo_sessions_are_isolated_and_cookie_mutations_require_origin(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("RECONGUARD_DEMO_ENABLED", "1")
    origin = {"Origin": "http://localhost:3000"}
    assert c.post("/auth/demo").status_code == 403
    assert c.post("/auth/demo", headers={"Origin": "https://evil.example"}).status_code == 403
    response = c.post("/auth/demo", headers=origin)
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    first = c.cookies.get("rg_session")
    assert c.get("/batches").json()["batches"] == []
    assert c.post("/reviews/r1/approve", json={}).status_code == 403
    assert c.post("/reviews/r1/approve", headers=origin, json={}).status_code == 404
    assert c.post("/auth/demo", headers=origin).status_code == 200
    assert verify_token(first).workspace_id != verify_token(c.cookies.get("rg_session")).workspace_id
    assert c.post("/auth/logout", headers=origin).status_code == 200
    assert c.get("/batches").status_code == 401


def test_limits_cover_json_multipart_and_csv_rows(client):
    c, _ = client
    headers = credentials()
    assert c.post("/batches", headers=headers, content=b"x" * (MAX_JSON_BYTES + 1)).status_code == 413
    files = {"ledger_file": ("l.csv", b"x" * (MAX_FILE_BYTES + 1)),
             "settlement_file": ("s.csv", b"x")}
    assert c.post("/batches/upload", headers=headers, files=files).status_code == 413
    csv = b"ledger_id,vendor_name,amount,txn_date\n" + b"L,V,1,2026-01-01\n" * (MAX_ROWS + 1)
    _, errors = validate_and_parse_csv(csv, "ledger")
    assert "rows" in errors[0]["message"]
    assert c.post("/batches", headers=headers, json={
        "ledger_records": [{}] * (MAX_ROWS + 1), "settlement_records": [{}],
    }).status_code == 422


def test_streamed_request_is_bounded(client):
    c, _ = client
    def chunks():
        yield b"x" * MAX_JSON_BYTES
        yield b"x"
    assert c.post("/batches", headers=credentials(), content=chunks()).status_code == 413
    assert c.get("/batches?" + "x" * 4097, headers=credentials()).status_code == 414


def test_production_requires_secret_and_disables_demo_by_default(monkeypatch):
    from backend.app.security import signing_key, demo_enabled
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.delenv("RECONGUARD_AUTH_SECRET", raising=False)
    monkeypatch.delenv("RECONGUARD_DEMO_ENABLED", raising=False)
    with pytest.raises(RuntimeError):
        signing_key()
    assert not demo_enabled()
    monkeypatch.setenv("RECONGUARD_AUTH_SECRET", "x" * 32)
    assert len(signing_key()) == 32


@pytest.mark.parametrize("url", [
    "sqlite://",
    "postgresql+psycopg2://user:password@db.example.com/database",
    "postgresql+psycopg2://user@db.example.com/database?sslmode=require",
])
def test_production_rejects_unsafe_database_urls(url):
    from backend.app.db import validate_production_database_url
    with pytest.raises(RuntimeError):
        validate_production_database_url(url)


def test_production_accepts_tls_database_url():
    from backend.app.db import validate_production_database_url
    validate_production_database_url("postgresql+psycopg2://user:password@db.example.com/database?sslmode=require")


def test_production_rejects_unverified_model_before_loading(monkeypatch, tmp_path):
    import backend.app.pipeline as pipeline
    models = tmp_path / "models"
    models.mkdir()
    artifact = models / "untrusted.joblib"
    artifact.write_bytes(b"untrusted")
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.setenv("RECONGUARD_MODEL_SHA256", "0" * 64)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "MODEL_BUNDLE_PATH", artifact)
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setattr(pipeline.joblib, "load", lambda _: pytest.fail("Unverified model was loaded"))
    with pytest.raises(RuntimeError, match="checksum"):
        pipeline._load_model_bundle()


def test_production_rejects_model_outside_models_even_with_matching_checksum(monkeypatch, tmp_path):
    import hashlib
    import backend.app.pipeline as pipeline
    (tmp_path / "models").mkdir()
    artifact = tmp_path / "outside.joblib"
    artifact.write_bytes(b"untrusted")
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.setenv("RECONGUARD_MODEL_SHA256", hashlib.sha256(artifact.read_bytes()).hexdigest())
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "MODEL_BUNDLE_PATH", tmp_path / "models" / ".." / artifact.name)
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setattr(pipeline.joblib, "load", lambda _: pytest.fail("Unsafe model was loaded"))
    with pytest.raises(RuntimeError, match="path"):
        pipeline._load_model_bundle()


def test_production_accepts_pinned_model_checksum(monkeypatch):
    import backend.app.pipeline as pipeline
    monkeypatch.setenv("RECONGUARD_ENV", "production")
    monkeypatch.delenv("RECONGUARD_MODEL_SHA256", raising=False)
    monkeypatch.setattr(pipeline, "MODEL_BUNDLE_PATH", pipeline.ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib")
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setattr(pipeline.joblib, "load", lambda _: {})
    assert pipeline._load_model_bundle() == {}


def test_source_lookup_is_scoped_to_its_batch(client):
    from backend.app.api.main import _recompute_full_features
    _, db = client
    db.add(Batch(id="b2", workspace_id="b", batch_hash="hash", status="COMPLETED"))
    db.add(SourceRecord(id="l1", batch_id="b2", record_type="LEDGER",
                        public_id="l1", raw_data={"private": "other workspace"}))
    db.commit()
    decision = db.get(ReconciliationDecision, "d1")
    _, _, sources = _recompute_full_features(decision, db)
    assert sources["l1"] == {}


def test_same_content_and_record_ids_can_be_reused_in_different_workspaces(client):
    c, _ = client
    payload = {
        "ledger_records": [{"ledger_id": "ledger", "vendor_name": "Acme", "amount": 100, "txn_date": "2026-01-01"}],
        "settlement_records": [{"settlement_id": "settlement", "vendor_name": "Acme", "amount": 100, "txn_date": "2026-01-01"}],
    }
    a = c.post("/batches", headers=credentials("a"), json=payload)
    b = c.post("/batches", headers=credentials("b"), json=payload)
    assert a.status_code == b.status_code == 200
    assert a.json()["status"] == b.json()["status"] == "COMPLETED"
    assert a.json()["batch_id"] != b.json()["batch_id"]
    assert c.post("/batches", headers=credentials("a"), json=payload).json()["batch_id"] == a.json()["batch_id"]
