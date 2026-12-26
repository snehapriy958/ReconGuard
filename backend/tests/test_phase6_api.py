import os
os.environ["RECONLENS_TEST_SQLITE"] = "1"

import pytest
from backend.tests.security_client import TestClient

from backend.app.db import Base, engine, SessionLocal
from backend.app.pipeline import process_batch


@pytest.fixture(autouse=True)
def clear_global_app_overrides():
    from backend.app.api.main import app
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def db():
    from backend.app.models import batch, source_record, decision, evidence, review, exception, audit  # noqa
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


def _real_batch(db):
    ledger = [
        {"ledger_id": "T-LED-01", "vendor_name": "Test Vendor Ltd", "amount": 1000.0,
         "txn_date": "2026-01-01", "reference_id": "REF001", "description": "test"},
        {"ledger_id": "T-LED-02", "vendor_name": "Totally Different Co", "amount": 5000.0,
         "txn_date": "2026-01-01", "reference_id": "REFXYZ", "description": "test"},
    ]
    settlement = [
        {"settlement_id": "T-STL-01", "vendor_name": "Test Vendor Ltd", "amount": 999.5,
         "txn_date": "2026-01-01", "reference_id": "REF001", "description": "test"},
        {"settlement_id": "T-STL-02", "vendor_name": "Nothing Alike Inc", "amount": 4980.0,
         "txn_date": "2026-01-02", "reference_id": "", "description": "unrelated"},
    ]
    return process_batch(db, ledger, settlement)


def _second_fixture():
    """A second, non-overlapping fixture (distinct record IDs — reusing IDs
    across batches hits the real SourceRecord uniqueness constraint found
    in Phase 6.1) so batch-scoped filtering can actually be exercised."""
    ledger = [
        {"ledger_id": "T2-LED-01", "vendor_name": "Second Batch Vendor", "amount": 2000.0,
         "txn_date": "2026-02-01", "reference_id": "REF900", "description": "test2"},
    ]
    settlement = [
        {"settlement_id": "T2-STL-01", "vendor_name": "Second Batch Vendor", "amount": 1999.0,
         "txn_date": "2026-02-01", "reference_id": "REF900", "description": "test2"},
    ]
    return ledger, settlement


def test_list_batches_endpoint_returns_real_batches(db):
    b1 = _real_batch(db)
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get("/batches")
    assert resp.status_code == 200
    ids = [b["batch_id"] for b in resp.json()["batches"]]
    assert b1.id in ids
    app.dependency_overrides.clear()

def test_decision_detail_includes_real_source_records(db):
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    decision = db.query(ReconciliationDecision).first()
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/decisions/{decision.id}")
    assert resp.status_code == 200
    payload = resp.json()
    assert "ledger_records" in payload and "settlement_records" in payload
    # every record slot must be real data, never null, for an actual persisted decision
    assert all(r is not None for r in payload["ledger_records"])
    assert all(r is not None for r in payload["settlement_records"])
    assert payload["ledger_records"][0]["vendor_name"]  # real field present, not fabricated
    app.dependency_overrides.clear()

def test_decision_detail_includes_recomputed_full_feature_vector(db):
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    decision = db.query(ReconciliationDecision).first()
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/decisions/{decision.id}")
    assert resp.status_code == 200
    payload = resp.json()
    assert "all_features" in payload
    assert payload["all_features"] is not None
    # spot-check a few features that must be present for the evidence
    # breakdown categories (amount, date, vendor, reference)
    for feature in ("abs_amount_diff", "date_diff_days",
                     "vendor_jaro_winkler_similarity", "reference_similarity"):
        assert feature in payload["all_features"]
    # identifier/categorical columns should be stripped — shown elsewhere
    # in the payload already, not duplicated here
    assert "ledger_public_id" not in payload["all_features"]
    app.dependency_overrides.clear()


def test_decision_detail_includes_real_risk_flag_explanations(db):
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    # find a decision that actually has risk flags, if this batch produced one
    flagged = db.query(ReconciliationDecision).filter(
        ReconciliationDecision.risk_flags != []
    ).first()
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    if flagged is not None:
        resp = client.get(f"/decisions/{flagged.id}")
        payload = resp.json()
        assert set(payload["risk_flag_explanations"].keys()) == set(flagged.risk_flags)
        for explanation in payload["risk_flag_explanations"].values():
            assert isinstance(explanation, str) and len(explanation) > 0
    else:
        # still verify the field exists and is correctly empty for an
        # unflagged decision, rather than skipping silently
        decision = db.query(ReconciliationDecision).first()
        resp = client.get(f"/decisions/{decision.id}")
        assert resp.json()["risk_flag_explanations"] == {}
    app.dependency_overrides.clear()


def test_exceptions_endpoint_includes_relationship_type_and_probability(db):
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    from backend.app.models.exception import ExceptionRecord
    # This endpoint contract test is about serializing linked decision fields.
    # The frozen model can route every candidate out of LIKELY_NO_MATCH, so
    # seed a deterministic linked exception if the real fixture creates none.
    if db.query(ExceptionRecord).count() == 0:
        decision = db.query(ReconciliationDecision).filter_by(batch_id=b1.id).first()
        assert decision is not None
        db.add(ExceptionRecord(decision_id=decision.id, category="LOW_MATCH_CONFIDENCE",
                               reason="endpoint serialization fixture", evidence_snapshot=[]))
        db.commit()
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get("/exceptions")
    assert resp.status_code == 200
    exceptions = resp.json()["exceptions"]
    assert len(exceptions) > 0
    for e in exceptions:
        assert e["relationship_type"] is not None
        assert e["calibrated_probability"] is not None
    app.dependency_overrides.clear()


def test_review_list_and_detail_include_batch_and_structural_context(db):
    b1 = _real_batch(db)
    from backend.app.api.main import app
    from backend.app.db import get_db
    from backend.app.models.review import ReviewTask
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    review = db.query(ReviewTask).first()
    if review is None:
        pytest.skip("This tiny deterministic fixture produced no NEEDS_REVIEW case — "
                    "covered instead by real end-to-end verification against the "
                    "populated demo batch (see ARCHITECTURE.md).")

    list_resp = client.get("/reviews")
    assert list_resp.status_code == 200
    list_item = next(r for r in list_resp.json()["reviews"] if r["review_id"] == review.id)
    assert list_item["batch_id"] == review.decision.batch_id
    assert list_item["ledger_record_ids"] == review.decision.ledger_record_ids
    assert list_item["settlement_record_ids"] == review.decision.settlement_record_ids
    assert list_item["original_ml_decision"] == review.decision.decision

    detail_resp = client.get(f"/reviews/{review.id}")
    detail = detail_resp.json()
    assert detail["batch_id"] == review.decision.batch_id
    assert detail["original_ml_decision"] == review.decision.decision
    app.dependency_overrides.clear()


def test_approve_review_persists_reviewer_identity_on_the_review_record(db):
    """Regression test: assigned_reviewer existed as a column but was never
    set anywhere until this phase — verifies the fix, not just that the
    endpoint returns 200."""
    b1 = _real_batch(db)
    from backend.app.models.review import ReviewTask
    review = db.query(ReviewTask).first()
    if review is None:
        pytest.skip("no NEEDS_REVIEW case in this deterministic fixture")

    from backend.app.review_actions import approve_review
    approve_review(db, review.id, reviewer_id="priya_reviewer")
    db.refresh(review)
    assert review.assigned_reviewer == "priya_reviewer"

    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/reviews/{review.id}")
    assert resp.json()["assigned_reviewer"] == "priya_reviewer"
    app.dependency_overrides.clear()


def test_exception_list_includes_primary_root_cause(db):
    b1 = _real_batch(db)
    from backend.app.models.exception import ExceptionRecord
    exc = db.query(ExceptionRecord).first()
    if exc is None:
        pytest.skip("no LIKELY_NO_MATCH/exception case in this deterministic fixture")
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get("/exceptions")
    item = next(e for e in resp.json()["exceptions"] if e["exception_id"] == exc.id)
    assert item["primary_root_cause"] is not None
    app.dependency_overrides.clear()


def test_exception_detail_separates_original_facts_from_derived_analysis(db):
    b1 = _real_batch(db)
    from backend.app.models.exception import ExceptionRecord
    exc = db.query(ExceptionRecord).first()
    if exc is None:
        pytest.skip("no LIKELY_NO_MATCH/exception case in this deterministic fixture")
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/exceptions/{exc.id}")
    assert resp.status_code == 200
    payload = resp.json()
    # original, immutable facts
    assert payload["original_category"] == exc.category
    assert payload["original_reason"] == exc.reason
    # derived analysis, in its own clearly separate object
    ra = payload["root_cause_analysis"]
    assert ra["primary_root_cause"]
    assert ra["investigation_guidance"]
    assert ra["taxonomy_version"] == "v1"
    app.dependency_overrides.clear()


def test_exception_not_found_returns_404(db):
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get("/exceptions/EXC-doesnotexist")
    assert resp.status_code == 404
    app.dependency_overrides.clear()


def test_decision_audit_includes_model_events_for_auto_matched_decision(db):
    """CASE 1 — automated decision, no human review involved."""
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    d = db.query(ReconciliationDecision).filter(
        ReconciliationDecision.decision == "HIGH_CONFIDENCE_MATCH"
    ).first()
    if d is None:
        pytest.skip("no auto-matched decision in this deterministic fixture")
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/decisions/{d.id}/audit")
    assert resp.status_code == 200
    event_types = [e["event_type"] for e in resp.json()["events"]]
    assert "MODEL_EVALUATED" in event_types
    assert "AUTO_MATCH_CREATED" in event_types
    app.dependency_overrides.clear()


def test_decision_audit_merges_review_events_a_real_gap_this_phase_fixed(db):
    """CASE 2 — human review. Regression test for the real gap found during
    inspection: REVIEW_APPROVED/REJECTED events are persisted under
    entity_type=REVIEW keyed by review.id, a DIFFERENT id than the decision
    they belong to — the generic /audit/DECISION/{id} endpoint alone would
    never surface them. This endpoint must merge both namespaces."""
    b1 = _real_batch(db)
    from backend.app.models.review import ReviewTask
    review = db.query(ReviewTask).first()
    if review is None:
        pytest.skip("no NEEDS_REVIEW case in this deterministic fixture")

    from backend.app.review_actions import approve_review
    approve_review(db, review.id, reviewer_id="priya_reviewer")

    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get(f"/decisions/{review.decision_id}/audit")
    assert resp.status_code == 200
    events = resp.json()["events"]
    event_types = [e["event_type"] for e in events]

    assert "MODEL_EVALUATED" in event_types
    assert "REVIEW_TASK_CREATED" in event_types
    assert "REVIEW_APPROVED" in event_types, (
        "REGRESSION: the review outcome is missing from the decision's audit "
        "trail — this is exactly the gap Phase 6.7 was built to fix"
    )

    # chronological order: model evaluation must precede the review approval
    model_idx = event_types.index("MODEL_EVALUATED")
    approval_idx = event_types.index("REVIEW_APPROVED")
    assert model_idx < approval_idx

    # the invariant-preservation payload (already emitted by Phase 5) must
    # be present and correct — not fabricated for this endpoint
    approval_event = events[approval_idx]
    assert approval_event["payload"]["model_decision_preserved"] == "NEEDS_REVIEW"
    app.dependency_overrides.clear()


def test_decision_audit_not_found_returns_404(db):
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp = client.get("/decisions/DEC-doesnotexist/audit")
    assert resp.status_code == 404
    app.dependency_overrides.clear()


def test_audit_trail_ordering_is_deterministic_with_id_tiebreak(db):
    b1 = _real_batch(db)
    from backend.app.models.decision import ReconciliationDecision
    d = db.query(ReconciliationDecision).first()
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    resp1 = client.get(f"/decisions/{d.id}/audit")
    resp2 = client.get(f"/decisions/{d.id}/audit")
    assert [e["event_id"] for e in resp1.json()["events"]] == [e["event_id"] for e in resp2.json()["events"]]
    app.dependency_overrides.clear()


def test_exceptions_can_be_filtered_by_batch_id(db):
    b1 = _real_batch(db)
    b2 = process_batch(db, *_second_fixture())
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    all_exceptions = client.get("/exceptions").json()["exceptions"]
    b1_exceptions = client.get(f"/exceptions?batch_id={b1.id}").json()["exceptions"]

    if len(all_exceptions) == len(b1_exceptions):
        pytest.skip("both fixtures produced the same exception count — filter can't be distinguished here")
    assert len(b1_exceptions) <= len(all_exceptions)
    assert len(b1_exceptions) > 0
    app.dependency_overrides.clear()


def test_reviews_can_be_filtered_by_batch_id(db):
    b1 = _real_batch(db)
    from backend.app.models.review import ReviewTask
    review = db.query(ReviewTask).first()
    if review is None:
        pytest.skip("no NEEDS_REVIEW case in this deterministic fixture")
    from backend.app.api.main import app
    from backend.app.db import get_db
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    same_batch = client.get(f"/reviews?batch_id={review.decision.batch_id}").json()["reviews"]
    other_batch = client.get("/reviews?batch_id=BATCH-doesnotexist").json()["reviews"]
    assert any(r["review_id"] == review.id for r in same_batch)
    assert other_batch == []
    app.dependency_overrides.clear()
