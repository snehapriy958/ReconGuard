"""
ReconLens — FastAPI backend. Deliberately no LLM agents, no RAG, no chatbot
layer — per spec section 5, the learned reconciliation engine IS the AI
here; this layer is orchestration, persistence, and human oversight.
"""
from typing import Literal, Optional
import logging
import os
from urllib.parse import urlsplit

# Public requests must not grow a shared on-disk embedding cache indefinitely.
os.environ.setdefault("RECONGUARD_EPHEMERAL_EMBEDDINGS", "1")

from fastapi import FastAPI, APIRouter, Depends, HTTPException, File, UploadFile, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
import secrets
from sqlalchemy.orm import Session

from backend.app.csv_validator import validate_and_parse_csv
from backend.app.demo_datasets import (
    list_demo_datasets,
    get_demo_dataset_metadata,
    get_demo_dataset_records,
    get_demo_dataset_file_path,
)
from backend.app.model_evaluation import get_model_evaluation_data
from backend.app.export import (
    generate_matched_export_csv,
    generate_exceptions_export_csv,
    generate_reconciliation_statement,
    BatchNotFoundError,
    BatchNotCompletedError,
)
from backend.app.portfolio import get_portfolio_analytics

from backend.app.db import get_db, init_db
from backend.app.demo_sessions import (DemoSession, create_demo, read_workspaces, online_run,
                                      SHOWCASE_WORKSPACE, processing_slot, validate_online_records,
                                      check_demo_capacity, cleanup_expired, now, DEMO_CANDIDATE_LIMIT)
from sqlalchemy import String, cast, or_, func, Integer
from backend.app.security import (
    Principal, get_principal, require_reviewer, issue_token, check_origin, limit_demo,
    demo_enabled, production, signing_key, verify_token, RequestBoundsMiddleware, MAX_FILE_BYTES, MAX_ROWS,
    StagingAccessMiddleware, validate_staging_configuration,
)
from backend.app.pipeline import process_batch, get_high_competition_threshold, CandidateLimitError
from backend.app.review_actions import approve_review, reject_review, ReviewNotFoundError, ReviewAlreadyResolvedError
from backend.app.audit import get_audit_trail, get_decision_audit_trail, get_batch_audit_trail
from backend.app.models.batch import Batch
from backend.app.models.decision import ReconciliationDecision
from backend.app.models.review import ReviewTask
from backend.app.models.exception import ExceptionRecord
from backend.app.models.source_record import SourceRecord
from backend.app.models.evidence import EvidenceRecord
from backend.app.models.audit import AuditEvent

from backend.app.workflow.risk import risk_explanation
from backend.app.workflow.exception_intelligence import analyze_exception
from ml.features.group_extractor import CandidateGroup, extract_group_features

app = FastAPI(title="ReconGuard API", version="1.0.0")
router = APIRouter(dependencies=[Depends(get_principal)])
app.add_middleware(RequestBoundsMiddleware)
logger = logging.getLogger("reconlens")


@app.exception_handler(CandidateLimitError)
async def candidate_limit_handler(request: Request, exc: CandidateLimitError):
    return JSONResponse({"detail": str(exc)}, status_code=413)


def process_online_batch(db, ledger, settlement, principal):
    return process_batch(db, ledger, settlement, workspace_id=principal.workspace_id,
                         max_candidates=DEMO_CANDIDATE_LIMIT if principal.demo else None)

# Frontend (Next.js dev server, typically :3000) calls this API cross-origin.
# Scoped to local dev origins only — this is a local demonstration project,
# not a deployed multi-tenant service, so a permissive-but-explicit list is
# appropriate rather than a wildcard.
_configured_cors_origins = os.environ.get("RECONGUARD_CORS_ORIGINS")
_allowed_cors_origins = (
    [origin.strip() for origin in _configured_cors_origins.split(",") if origin.strip()]
    if _configured_cors_origins is not None
    else ["http://localhost:3000", "http://127.0.0.1:3000"]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=True,
)
app.add_middleware(StagingAccessMiddleware)


@app.on_event("startup")
def _startup():
    validate_staging_configuration()
    signing_key()
    if production() and not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    if "*" in _allowed_cors_origins:
        raise RuntimeError("Wildcard CORS origins are not supported")
    if production() and not _allowed_cors_origins:
        raise RuntimeError("RECONGUARD_CORS_ORIGINS is required in production")
    if production():
        for origin in _allowed_cors_origins:
            parsed = urlsplit(origin)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                    or parsed.path or parsed.query or parsed.fragment or "*" in origin):
                raise RuntimeError("Production origins must be exact HTTPS origins")
    if production() and os.getenv("RECONGUARD_EMBEDDING_BACKEND") != "fallback_ngram_hash":
        raise RuntimeError("Production requires the validated lightweight embedding backend")
    if demo_enabled() and os.getenv("RECONGUARD_EMBEDDING_BACKEND") != "fallback_ngram_hash":
        raise RuntimeError("Public demo requires the validated lightweight embedding backend")
    init_db()
    # Warm the embedding backend now (paying the ~75s HuggingFace-timeout-then-
    # fallback cost once, at process startup) rather than on the first real
    # request to GET /decisions/{id} — see ARCHITECTURE.md "Important
    # Failures" for how this was discovered (a 68-75s decision-detail load).
    from ml.features.embeddings import get_shared_backend
    get_shared_backend()
    if production():
        from backend.app.pipeline import _load_model_bundle
        _load_model_bundle()
    logger.info('{"event":"startup_complete"}')


# ---------------- health ----------------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    from sqlalchemy import text
    from backend.app.db import engine
    from backend.app.pipeline import _load_model_bundle
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        _load_model_bundle()
    except Exception:
        logger.error('{"event":"readiness_failed"}')
        return Response('{"status":"unavailable"}', status_code=503, media_type="application/json")
    return {"status": "ready"}


@app.get("/auth/session")
def session_status(request: Request, db: Session = Depends(get_db)):
    try:
        principal = get_principal(request, db)
    except HTTPException:
        principal = None
    return {"authenticated": principal is not None, "demo_enabled": demo_enabled()}


@app.post("/auth/demo")
def start_demo(request: Request, response: Response, db: Session = Depends(get_db)):
    if not demo_enabled():
        raise HTTPException(404, "Demo access is disabled")
    check_origin(request)
    limit_demo(request)
    identifier = secrets.token_hex(16)
    principal = Principal("demo-" + identifier, "recruiter-" + identifier, "reviewer")
    create_demo(db, principal.workspace_id, principal.subject)
    response.set_cookie("rg_session", issue_token(principal, 3600), max_age=3600,
                        httponly=True, secure=production(), samesite="lax", path="/")
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True}


@app.post("/auth/login")
def login(request: Request, response: Response, db: Session = Depends(get_db)):
    check_origin(request)
    principal = get_principal(request, db)
    token = request.headers.get("authorization", "").partition(" ")[2]
    if not token:
        raise HTTPException(401, "Bearer credentials required")
    verify_token(token)
    response.set_cookie("rg_session", token, max_age=3600, httponly=True,
                        secure=production(), samesite="lax", path="/")
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True, "subject": principal.subject}


@app.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    check_origin(request)
    try:
        principal = get_principal(request, db)
    except HTTPException:
        principal = None
    if principal and principal.demo:
        row = db.get(DemoSession, principal.workspace_id)
        if row:
            row.expires_at = now()
            db.commit()
            cleanup_expired(db)
    response.delete_cookie("rg_session", path="/", secure=production(), httponly=True, samesite="lax")
    return {"authenticated": False}


# ---------------- schemas ----------------

class LedgerRecordIn(BaseModel):
    model_config = ConfigDict(str_max_length=4096, allow_inf_nan=False)
    ledger_id: str
    vendor_name: str
    amount: float
    txn_date: str
    # Optional[str], not just str="" — a submitting client (or our own
    # pipeline's NaN sanitizer) may legitimately send null for a missing
    # reference/description. Rejecting None here was a real bug caught while
    # submitting a real batch through the HTTP API (see ARCHITECTURE.md
    # "Important Failures") — a client that already treats missing fields as
    # null shouldn't have to know this API wants "" specifically.
    reference_id: Optional[str] = ""
    description: Optional[str] = ""

    @field_validator("reference_id", "description", mode="before")
    @classmethod
    def _null_to_empty(cls, v):
        return "" if v is None else v


class SettlementRecordIn(BaseModel):
    model_config = ConfigDict(str_max_length=4096, allow_inf_nan=False)
    settlement_id: str
    vendor_name: str
    amount: float
    txn_date: str
    reference_id: Optional[str] = ""
    description: Optional[str] = ""

    @field_validator("reference_id", "description", mode="before")
    @classmethod
    def _null_to_empty(cls, v):
        return "" if v is None else v


class BatchIn(BaseModel):
    ledger_records: list[LedgerRecordIn] = Field(min_length=1, max_length=MAX_ROWS)
    settlement_records: list[SettlementRecordIn] = Field(min_length=1, max_length=MAX_ROWS)


class ReviewActionIn(BaseModel):
    reviewer_id: Optional[str] = Field(default=None, max_length=128)
    comment: Optional[str] = Field(default=None, max_length=2000)


# ---------------- helpers ----------------

def _batch_in_workspace(db: Session, batch_id: str, principal: Principal, *, read=False):
    scopes = read_workspaces(principal) if read else [principal.workspace_id]
    batch = db.query(Batch).filter(Batch.id == batch_id, Batch.workspace_id.in_(scopes)).first()
    if batch is None:
        raise HTTPException(404, "Batch not found")
    return batch


def _decision_in_workspace(db: Session, decision_id: str, principal: Principal, *, read=False):
    scopes = read_workspaces(principal) if read else [principal.workspace_id]
    decision = (db.query(ReconciliationDecision).join(Batch)
                .filter(ReconciliationDecision.id == decision_id, Batch.workspace_id.in_(scopes)).first())
    if decision is None:
        raise HTTPException(404, "Decision not found")
    return decision


def _review_in_workspace(db: Session, review_id: str, principal: Principal, *, read=False):
    scopes = read_workspaces(principal) if read else [principal.workspace_id]
    review = (db.query(ReviewTask).join(ReconciliationDecision).join(Batch)
              .filter(ReviewTask.id == review_id, Batch.workspace_id.in_(scopes)).first())
    if review is None:
        raise HTTPException(404, "Review not found")
    return review


def _validate_records(ledger, settlement):
    ids = [r["ledger_id"] for r in ledger] + [r["settlement_id"] for r in settlement]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Record identifiers must be unique within a batch")


def _page(query, order, limit, offset):
    total = query.order_by(None).count()
    return query.order_by(*order).offset(offset).limit(limit).all(), {"total": total, "limit": limit, "offset": offset}


def _search(query, search, *columns):
    if search:
        query = query.filter(or_(*(cast(c, String).icontains(search, autoescape=True) for c in columns)))
    return query

def _decision_to_dict(d: ReconciliationDecision) -> dict:
    return {
        "decision_id": d.id, "batch_id": d.batch_id,
        "ledger_record_ids": d.ledger_record_ids, "settlement_record_ids": d.settlement_record_ids,
        "relationship_type": d.relationship_type,
        "model_name": d.model_name, "model_version": d.model_version,
        "probability": {"raw": d.raw_probability, "calibrated": d.calibrated_probability},
        "thresholds": {"high": d.high_threshold, "low": d.low_threshold},
        "decision": d.decision, "workflow_state": d.workflow_state,
        "risk_flags": d.risk_flags, "created_at": d.created_at.isoformat(),
    }


def _evidence_to_dict(e: EvidenceRecord) -> dict:
    return {"feature": e.feature_name, "value": e.feature_value,
            "direction": e.evidence_direction, "strength": e.evidence_strength}


def _audit_to_dict(e):
    return {"event_id": e.event_id, "event_type": e.event_type,
            "actor_type": e.actor_type, "actor_id": e.actor_id,
            "previous_state": e.previous_state, "new_state": e.new_state,
            "payload": e.payload, "timestamp": e.timestamp.isoformat(),
            "batch_id": e.batch_id, "sequence_number": e.sequence_number}


# ---------------- batches ----------------

@router.get("/batches")
def list_batches(db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    batches = db.query(Batch).filter(Batch.workspace_id.in_(read_workspaces(principal))).order_by(Batch.created_at.desc(), Batch.id.desc()).all()
    return {"batches": [
        {"batch_id": b.id, "status": b.status, "n_ledger_records": b.n_ledger_records,
         "n_settlement_records": b.n_settlement_records, "created_at": b.created_at.isoformat(),
         "summary": b.summary, "read_only": b.workspace_id == SHOWCASE_WORKSPACE}
        for b in batches
    ]}


@router.post("/batches")
def create_batch(payload: BatchIn, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    require_reviewer(principal)
    ledger_records = [r.model_dump() for r in payload.ledger_records]
    settlement_records = [r.model_dump() for r in payload.settlement_records]
    _validate_records(ledger_records, settlement_records)
    with online_run(db, principal, ledger_records, settlement_records):
        batch = process_online_batch(db, ledger_records, settlement_records, principal)
    return {"batch_id": batch.id, "status": batch.status, "summary": batch.summary}


@router.post("/batches/upload")
async def upload_batch(
    ledger_file: UploadFile = File(..., description="Ledger CSV file"),
    settlement_file: UploadFile = File(..., description="Settlement CSV file"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    require_reviewer(principal)
    ledger_bytes = await ledger_file.read(MAX_FILE_BYTES + 1)
    settlement_bytes = await settlement_file.read(MAX_FILE_BYTES + 1)
    if len(ledger_bytes) > MAX_FILE_BYTES or len(settlement_bytes) > MAX_FILE_BYTES:
        raise HTTPException(413, "CSV file too large")

    ledger_records, ledger_errors = validate_and_parse_csv(ledger_bytes, "ledger")
    settlement_records, settlement_errors = validate_and_parse_csv(settlement_bytes, "settlement")

    all_errors = ledger_errors + settlement_errors
    if all_errors:
        raise HTTPException(
            status_code=400,
            detail={"message": "CSV validation failed", "errors": all_errors},
        )

    _validate_records(ledger_records, settlement_records)
    with online_run(db, principal, ledger_records, settlement_records):
        batch = process_online_batch(db, ledger_records, settlement_records, principal)
    return {"batch_id": batch.id, "status": batch.status, "summary": batch.summary}



@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    batch = _batch_in_workspace(db, batch_id, principal, read=True)
    reconciled = None
    if batch.status == "COMPLETED":
        # Count distinct source IDs across completed workflow decisions, including
        # structural groups and records shared by multiple candidates.
        rows = db.query(ReconciliationDecision.ledger_record_ids, ReconciliationDecision.settlement_record_ids).filter(
            ReconciliationDecision.batch_id == batch.id,
            ReconciliationDecision.workflow_state.in_(["AUTO_MATCHED", "APPROVED_BY_REVIEWER"]),
        )
        ledger_ids, settlement_ids = set(), set()
        for lids, sids in rows:
            ledger_ids.update(lids or [])
            settlement_ids.update(sids or [])
        reconciled = {"ledger": len(ledger_ids), "settlement": len(settlement_ids)}
    return {"batch_id": batch.id, "status": batch.status, "summary": batch.summary,
            "n_ledger_records": batch.n_ledger_records, "n_settlement_records": batch.n_settlement_records,
            "reconciled_source_records": reconciled,
            "created_at": batch.created_at.isoformat(),
            "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
            "failure_reason": batch.failure_reason, "read_only": batch.workspace_id == SHOWCASE_WORKSPACE}


@router.get("/batches/{batch_id}/decisions")
def get_batch_decisions(batch_id: str, limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0),
                        decision: Optional[str] = None, relationship: Optional[str] = None,
                        risk: Optional[Literal["flagged", "none"]] = None,
                        search: Optional[str] = Query(None, max_length=100),
                        db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    _batch_in_workspace(db, batch_id, principal, read=True)
    q = db.query(ReconciliationDecision).filter(ReconciliationDecision.batch_id == batch_id)
    if decision:
        q = q.filter(ReconciliationDecision.decision == decision)
    if relationship:
        q = q.filter(ReconciliationDecision.relationship_type == relationship)
    if risk:
        from sqlalchemy import func
        flag_count = func.json_array_length(ReconciliationDecision.risk_flags)
        q = q.filter(flag_count > 0 if risk == "flagged" else flag_count == 0)
    q = _search(q, search, ReconciliationDecision.ledger_record_ids, ReconciliationDecision.settlement_record_ids)
    rows, page = _page(q, [ReconciliationDecision.created_at, ReconciliationDecision.id], limit, offset)
    return {"batch_id": batch_id, "decisions": [_decision_to_dict(d) for d in rows], "page": page}


@router.get("/batches/{batch_id}/transactions")
def batch_transactions(batch_id: str, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                       record_type: Optional[str] = None, search: Optional[str] = Query(None, max_length=100),
                       db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    _batch_in_workspace(db, batch_id, principal, read=True)
    q = db.query(SourceRecord).filter(SourceRecord.batch_id == batch_id)
    if record_type:
        q = q.filter(SourceRecord.record_type == record_type)
    q = _search(q, search, SourceRecord.id, SourceRecord.raw_data)
    rows, page = _page(q, [SourceRecord.record_type, SourceRecord.id], limit, offset)
    return {"transactions": [{"id": r.id, "type": r.record_type, "data": r.raw_data} for r in rows], "page": page}


@router.get("/batches/{batch_id}/insights")
def batch_insights(batch_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    _batch_in_workspace(db, batch_id, principal, read=True)
    bucket = cast(func.floor(ReconciliationDecision.calibrated_probability * 10), Integer)
    counts = db.query(bucket, func.count()).filter(ReconciliationDecision.batch_id == batch_id).group_by(bucket).all()
    thresholds = db.query(func.min(ReconciliationDecision.low_threshold), func.min(ReconciliationDecision.high_threshold)).filter(
        ReconciliationDecision.batch_id == batch_id).one()
    categories = (db.query(ExceptionRecord.category, func.count()).join(ReconciliationDecision)
                  .filter(ReconciliationDecision.batch_id == batch_id).group_by(ExceptionRecord.category).all())
    return {"confidence_buckets": [{"bucket": min(9, int(k)), "count": n} for k, n in counts],
            "thresholds": {"low": thresholds[0], "high": thresholds[1]},
            "exception_categories": [{"category": k, "count": n} for k, n in categories]}


@router.get("/batches/{batch_id}/audit")
def get_batch_audit(batch_id: str, limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0),
                    event_type: Optional[str] = None, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    _batch_in_workspace(db, batch_id, principal, read=True)
    from backend.app.models.audit import AuditEvent
    q = db.query(AuditEvent).filter(AuditEvent.batch_id == batch_id)
    if event_type:
        q = q.filter(AuditEvent.event_type == event_type)
    rows, page = _page(q, [AuditEvent.sequence_number, AuditEvent.id], limit, offset)
    return {"batch_id": batch_id, "events": [_audit_to_dict(e) for e in rows], "page": page}


# ---------------- decisions (confidence card) ----------------

def _recompute_full_features(d: ReconciliationDecision, db: Session) -> tuple[dict | None, bool, dict]:
    """Shared by GET /decisions/{id} and the exception endpoints — one
    recomputation path, not two copies of the same logic (spec's explicit
    instruction: reuse, don't duplicate). Returns (features_or_None,
    all_source_records_present, ledger_and_settlement_raw_by_id).
    """
    all_ids = list(d.ledger_record_ids) + list(d.settlement_record_ids)
    source_records = db.query(SourceRecord).filter(SourceRecord.batch_id == d.batch_id, SourceRecord.id.in_(all_ids)).all()
    by_id = {r.id: r.raw_data for r in source_records}
    all_present = all(by_id.get(i) is not None for i in all_ids)

    if not all_present:
        return None, False, by_id

    try:
        import pandas as pd
        ledger_rows = [{"ledger_id": lid, **by_id[lid]} for lid in d.ledger_record_ids]
        settlement_rows = [{"settlement_id": sid, **by_id[sid]} for sid in d.settlement_record_ids]
        ledger_idx = pd.DataFrame(ledger_rows).set_index("ledger_id")
        settlement_idx = pd.DataFrame(settlement_rows).set_index("settlement_id")
        has_description = "description" in ledger_idx.columns and "description" in settlement_idx.columns
        group = CandidateGroup(ledger_ids=tuple(d.ledger_record_ids), settlement_ids=tuple(d.settlement_record_ids))
        feature_df, _ = extract_group_features([group], ledger_idx, settlement_idx, has_description)
        row = feature_df.iloc[0].to_dict()
        for k in ("ledger_public_id", "settlement_public_id", "relationship_type_candidate"):
            row.pop(k, None)
        return row, True, by_id
    except Exception:
        logger.exception(f"feature recomputation failed for decision {d.id}")
        return None, True, by_id


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    d = _decision_in_workspace(db, decision_id, principal, read=True)
    evidence = db.query(EvidenceRecord).filter(EvidenceRecord.decision_id == decision_id).all()

    features, _, by_id = _recompute_full_features(d, db)

    payload = _decision_to_dict(d)
    review = db.query(ReviewTask).filter(ReviewTask.decision_id == decision_id).first()
    payload["review"] = {"review_id": review.id, "status": review.status} if review else None
    payload["evidence"] = [_evidence_to_dict(e) for e in evidence]
    payload["ledger_records"] = [by_id.get(lid) for lid in d.ledger_record_ids]
    payload["settlement_records"] = [by_id.get(sid) for sid in d.settlement_record_ids]

    # Real explanation text, sourced from the same risk_explanation()
    # function backend/app/workflow/risk.py already uses to build exception
    # reasons — reused here rather than duplicated in the frontend, so a
    # wording change only ever needs to happen in one place.
    payload["risk_flag_explanations"] = {
        flag: risk_explanation(flag, d.relationship_type, get_high_competition_threshold()) for flag in d.risk_flags
    }
    payload["all_features"] = features

    return payload


@router.get("/decisions/{decision_id}/audit")
def get_decision_audit(decision_id: str, limit: int = Query(100, ge=1, le=100),
                       offset: int = Query(0, ge=0), db: Session = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    d = _decision_in_workspace(db, decision_id, principal, read=True)
    review = db.query(ReviewTask).filter(ReviewTask.decision_id == decision_id).first()
    conditions = [((AuditEvent.entity_type == "DECISION") & (AuditEvent.entity_id == decision_id))]
    if review:
        conditions.append((AuditEvent.entity_type == "REVIEW") & (AuditEvent.entity_id == review.id))
    q = db.query(AuditEvent).filter(AuditEvent.batch_id == d.batch_id, or_(*conditions))
    events, page = _page(q, [AuditEvent.sequence_number.asc().nulls_last(), AuditEvent.id.asc()], limit, offset)
    return {
        "decision_id": decision_id,
        "events": [_audit_to_dict(e) for e in events],
        "page": page,
    }


# ---------------- review queue ----------------

def _review_to_dict(r: ReviewTask) -> dict:
    d = r.decision
    return {
        "review_id": r.id, "decision_id": r.decision_id, "status": r.status,
        "relationship_type": r.relationship_type,
        "calibrated_probability": r.calibrated_probability,
        "risk_flags": r.risk_flags, "created_at": r.created_at.isoformat(),
        # Joined through the existing ReviewTask.decision relationship —
        # not a new query pattern, just fields the queue genuinely needs
        # (spec: batch context, ledger/settlement groups, original ML
        # decision) that weren't previously selected.
        "batch_id": d.batch_id if d else None,
        "ledger_record_ids": d.ledger_record_ids if d else None,
        "settlement_record_ids": d.settlement_record_ids if d else None,
        "original_ml_decision": d.decision if d else None,
        "read_only": bool(d and d.batch.workspace_id == SHOWCASE_WORKSPACE),
    }


@router.get("/reviews")
def list_reviews(status: Optional[str] = None, batch_id: Optional[str] = None,
                 limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0),
                 search: Optional[str] = Query(None, max_length=100), db: Session = Depends(get_db),
                 principal: Principal = Depends(get_principal)):
    q = db.query(ReviewTask).join(ReconciliationDecision).join(Batch).filter(Batch.workspace_id.in_(read_workspaces(principal)))
    if status:
        q = q.filter(ReviewTask.status == status)
    if batch_id:
        q = q.filter(ReconciliationDecision.batch_id == batch_id)
    q = _search(q, search, ReviewTask.id, ReconciliationDecision.ledger_record_ids, ReconciliationDecision.settlement_record_ids)
    reviews, page = _page(q, [ReviewTask.created_at, ReviewTask.id], limit, offset)
    # Filtered in Python, not SQL: ReviewTask has no batch_id column of its
    # own (batch context only exists via the decision relationship), and
    # review volume at this project's scale doesn't justify a join just for
    # this filter — same reasoning already applied to _review_to_dict's
    # other decision-derived fields.
    return {"reviews": [_review_to_dict(r) for r in reviews], "page": page}


@router.get("/reviews/{review_id}")
def get_review(review_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    r = _review_in_workspace(db, review_id, principal, read=True)
    payload = _review_to_dict(r)
    payload["evidence_snapshot"] = r.evidence_snapshot
    payload["assigned_reviewer"] = r.assigned_reviewer
    payload["read_only"] = r.decision.batch.workspace_id == SHOWCASE_WORKSPACE
    payload["resolved_at"] = r.resolved_at.isoformat() if r.resolved_at else None
    return payload


@router.post("/reviews/{review_id}/approve")
def approve(review_id: str, payload: ReviewActionIn, db: Session = Depends(get_db),
            principal: Principal = Depends(get_principal)):
    require_reviewer(principal)
    _review_in_workspace(db, review_id, principal)
    if payload.reviewer_id is not None and payload.reviewer_id != principal.subject:
        raise HTTPException(403, "Reviewer identity mismatch")
    try:
        review = approve_review(db, review_id, principal.subject, payload.comment)
    except ReviewNotFoundError:
        raise HTTPException(404, "Review not found")
    except ReviewAlreadyResolvedError as e:
        raise HTTPException(409, str(e))
    return {"review_id": review.id, "status": review.status}


@router.post("/reviews/{review_id}/reject")
def reject(review_id: str, payload: ReviewActionIn, db: Session = Depends(get_db),
           principal: Principal = Depends(get_principal)):
    require_reviewer(principal)
    _review_in_workspace(db, review_id, principal)
    if payload.reviewer_id is not None and payload.reviewer_id != principal.subject:
        raise HTTPException(403, "Reviewer identity mismatch")
    try:
        review = reject_review(db, review_id, principal.subject, payload.comment)
    except ReviewNotFoundError:
        raise HTTPException(404, "Review not found")
    except ReviewAlreadyResolvedError as e:
        raise HTTPException(409, str(e))
    return {"review_id": review.id, "status": review.status}


# ---------------- exceptions ----------------

@router.get("/exceptions")
def list_exceptions(category: Optional[str] = None, batch_id: Optional[str] = None,
                    limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0),
                    search: Optional[str] = Query(None, max_length=100), db: Session = Depends(get_db),
                    principal: Principal = Depends(get_principal)):
    q = db.query(ExceptionRecord).join(ReconciliationDecision).join(Batch).filter(Batch.workspace_id.in_(read_workspaces(principal)))
    if category:
        q = q.filter(ExceptionRecord.category == category)
    if batch_id:
        q = q.filter(ReconciliationDecision.batch_id == batch_id)
    q = _search(q, search, ExceptionRecord.id, ExceptionRecord.reason, ReconciliationDecision.ledger_record_ids,
                ReconciliationDecision.settlement_record_ids)
    exceptions, page = _page(q, [ExceptionRecord.created_at, ExceptionRecord.id], limit, offset)
    result = []
    for e in exceptions:
        d = e.decision
        # List view: primary_root_cause only (cheap — reuses cached
        # feature recomputation, but full observed/contributing detail is
        # reserved for the single-item detail endpoint below to keep the
        # list endpoint fast for larger exception counts).
        primary_root_cause = {
            "NO_CANDIDATE_FOUND": "NO_VIABLE_CANDIDATE",
            "STRUCTURAL_AMBIGUITY": "STRUCTURAL_MATCH_FAILURE",
            "HIGH_COMPETITION": "WEAK_MATCH_EVIDENCE",
            "INSUFFICIENT_EVIDENCE": "WEAK_MATCH_EVIDENCE",
            "LOW_MATCH_CONFIDENCE": "MODEL_UNCERTAINTY",
        }.get(e.category)
        result.append({
            "exception_id": e.id, "decision_id": e.decision_id, "category": e.category,
            "reason": e.reason, "created_at": e.created_at.isoformat(),
            "relationship_type": d.relationship_type if d else None,
            "calibrated_probability": d.calibrated_probability if d else None,
            "ledger_record_ids": d.ledger_record_ids if d else None,
            "settlement_record_ids": d.settlement_record_ids if d else None,
            "risk_flags": d.risk_flags if d else None,
            "primary_root_cause": primary_root_cause,
        })
    return {"exceptions": result, "page": page}


@router.get("/exceptions/{exception_id}")
def get_exception(exception_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    e = (db.query(ExceptionRecord).join(ReconciliationDecision).join(Batch)
         .filter(ExceptionRecord.id == exception_id, Batch.workspace_id.in_(read_workspaces(principal))).first())
    if e is None:
        raise HTTPException(404, "Exception not found")
    d = e.decision

    features, all_present, _ = _recompute_full_features(d, db) if d else (None, False, {})
    analysis = analyze_exception(e.category, features, d.workflow_state if d else "FAILED", all_present,
                                 get_high_competition_threshold())

    return {
        "exception_id": e.id, "decision_id": e.decision_id,
        "batch_id": d.batch_id if d else None,
        "original_category": e.category,   # the original classify_exception() output — never overwritten
        "original_reason": e.reason,        # the original persisted reason text — never overwritten
        "created_at": e.created_at.isoformat(),
        "relationship_type": d.relationship_type if d else None,
        "calibrated_probability": d.calibrated_probability if d else None,
        "workflow_state": d.workflow_state if d else None,
        "risk_flags": d.risk_flags if d else None,
        "ledger_record_ids": d.ledger_record_ids if d else None,
        "settlement_record_ids": d.settlement_record_ids if d else None,
        # Derived root-cause analysis — clearly separated from the fields
        # above, which are the original, immutable, persisted facts (spec
        # Step 12: "clearly distinguish original facts from derived
        # analysis").
        "root_cause_analysis": {
            "primary_root_cause": analysis.primary_root_cause,
            "observed": analysis.observed,
            "interpretation": analysis.interpretation,
            "contributing_factors": analysis.contributing_factors,
            "investigation_guidance": analysis.investigation_guidance,
            "taxonomy_version": analysis.taxonomy_version,
        },
    }


# ---------------- audit ----------------

@router.get("/audit/{entity_type}/{entity_id}")
def audit_trail(entity_type: str, entity_id: str, limit: int = Query(100, ge=1, le=100),
                offset: int = Query(0, ge=0), db: Session = Depends(get_db),
                principal: Principal = Depends(get_principal)):
    kind = entity_type.upper()
    if kind == "BATCH":
        _batch_in_workspace(db, entity_id, principal, read=True)
    elif kind == "DECISION":
        _decision_in_workspace(db, entity_id, principal, read=True)
    elif kind == "REVIEW":
        _review_in_workspace(db, entity_id, principal, read=True)
    elif kind == "EXCEPTION":
        exists = (db.query(ExceptionRecord.id).join(ReconciliationDecision).join(Batch)
                  .filter(ExceptionRecord.id == entity_id, Batch.workspace_id.in_(read_workspaces(principal))).first())
        if not exists:
            raise HTTPException(404, "Exception not found")
    else:
        raise HTTPException(404, "Unknown audit entity")
    from backend.app.models.audit import AuditEvent
    q = db.query(AuditEvent).filter(AuditEvent.entity_type == kind, AuditEvent.entity_id == entity_id)
    events, page = _page(q, [AuditEvent.sequence_number.asc().nulls_last(), AuditEvent.id], limit, offset)
    return {"entity_type": entity_type, "entity_id": entity_id,
            "events": [_audit_to_dict(e) for e in events], "page": page}


# ---------------- model evaluation ----------------

@router.get("/model/evaluation")
def get_model_evaluation():
    return get_model_evaluation_data()


# ---------------- demo datasets ----------------

@router.get("/demo-datasets")
def get_demo_datasets():
    """List all available preconfigured demo reconciliation scenarios."""
    return {"datasets": list_demo_datasets()}


@router.post("/demo-datasets/{dataset_id}/process")
def process_demo_dataset_batch(dataset_id: str, db: Session = Depends(get_db),
                               principal: Principal = Depends(get_principal)):
    """Process an allowlisted demo scenario through the reconciliation pipeline."""
    require_reviewer(principal)
    if dataset_id == "recruiter-sample":
        from backend.app.seed_showcase import showcase_records
        with processing_slot(db):
            check_demo_capacity(db, principal)
            ledger_records, settlement_records = showcase_records(250, fictional_merchants=True)
            validate_online_records(ledger_records, settlement_records)
            batch = process_online_batch(db, ledger_records, settlement_records, principal)
        return {"batch_id": batch.id, "status": batch.status, "summary": batch.summary}
    meta = get_demo_dataset_metadata(dataset_id)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"Demo dataset '{dataset_id}' not found")

    try:
        ledger_records, settlement_records = get_demo_dataset_records(dataset_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Demo dataset '{dataset_id}' not found")
    except Exception as e:
        logger.exception("Failed to load demo dataset records for %s", dataset_id)
        raise HTTPException(status_code=500, detail=f"Failed to load demo dataset: {e}")

    with online_run(db, principal, ledger_records, settlement_records):
        batch = process_online_batch(db, ledger_records, settlement_records, principal)
    return {
        "batch_id": batch.id,
        "status": batch.status,
        "summary": batch.summary,
    }


@router.get("/demo-datasets/{dataset_id}/files/{file_type}")
def download_demo_dataset_file(dataset_id: str, file_type: str):
    """Download the raw CSV file for a given demo dataset and file type (ledger or settlement)."""
    if get_demo_dataset_metadata(dataset_id) is None:
        raise HTTPException(status_code=404, detail=f"Demo dataset '{dataset_id}' not found")
    try:
        path = get_demo_dataset_file_path(dataset_id, file_type)
        return FileResponse(
            path=str(path),
            media_type="text/csv",
            filename=f"{dataset_id}_{file_type}.csv",
        )
    except (KeyError, ValueError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Requested file not found")


# ---------------- export & close package ----------------

@router.get("/batches/{batch_id}/export/matched")
def export_matched_reconciliation(batch_id: str, db: Session = Depends(get_db),
                                  principal: Principal = Depends(get_principal)):
    """Export reconciled matched pairs (auto-matched and approved) as CSV."""
    _batch_in_workspace(db, batch_id, principal, read=True)
    try:
        csv_text = generate_matched_export_csv(db, batch_id)
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="reconguard_{batch_id}_matched.csv"'},
        )
    except BatchNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BatchNotCompletedError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/batches/{batch_id}/export/exceptions")
def export_exceptions(batch_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Export unresolved exception records as CSV."""
    _batch_in_workspace(db, batch_id, principal, read=True)
    try:
        csv_text = generate_exceptions_export_csv(db, batch_id)
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="reconguard_{batch_id}_exceptions.csv"'},
        )
    except BatchNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BatchNotCompletedError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/batches/{batch_id}/export/statement")
def export_statement(batch_id: str, db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Export reconciliation closing statement and verified financial invariants as JSON."""
    _batch_in_workspace(db, batch_id, principal, read=True)
    try:
        return generate_reconciliation_statement(db, batch_id)
    except BatchNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BatchNotCompletedError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------- portfolio analytics ----------------

@router.get("/analytics/portfolio")
def get_portfolio_analytics_endpoint(db: Session = Depends(get_db), principal: Principal = Depends(get_principal)):
    """Retrieve cross-batch portfolio reconciliation metrics and history."""
    return get_portfolio_analytics(db, workspace_id=principal.workspace_id)


app.include_router(router)
