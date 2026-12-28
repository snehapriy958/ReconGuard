"""
ReconLens — batch processing pipeline. This is where the ML system (Phases
1-4, unchanged) meets the workflow engine (Phase 5). No retraining, no
threshold changes — this module only orchestrates and persists.
"""
import json
import hashlib
import io
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from backend.app.audit import record_event, insert_batch_events
from sqlalchemy.exc import IntegrityError
from backend.app.bulk_persistence import bulk_insert_rows
from backend.app.idempotency import compute_batch_hash
from backend.app.models.batch import Batch, _uid as _new_batch_id
from backend.app.models.source_record import SourceRecord
from backend.app.models.decision import ReconciliationDecision, _uid as _new_decision_id
from backend.app.models.evidence import EvidenceRecord
from backend.app.models.review import ReviewTask, _uid as _new_review_id
from backend.app.models.exception import ExceptionRecord, _uid as _new_exception_id
from backend.app.models.audit import AuditEvent
from backend.app.workflow.state_machine import transition, transition_batch, InvalidTransitionError
from backend.app.workflow.risk import compute_risk_flags, classify_exception, risk_explanation
from backend.app.financials import FinancialAccumulator

ROOT = Path(__file__).parent.parent.parent
MODEL_CONFIG_PATH = ROOT / "configs" / "model_artifact.json"
_model_config = json.loads(MODEL_CONFIG_PATH.read_text(encoding="utf-8"))
os.environ.setdefault("RECONGUARD_EMBEDDING_BACKEND", _model_config["runtime_embedding_backend"])
_configured_bundle = os.environ.get("RECONGUARD_MODEL_ARTIFACT", _model_config["active_artifact"])
MODEL_BUNDLE_PATH = Path(_configured_bundle)
if not MODEL_BUNDLE_PATH.is_absolute():
    MODEL_BUNDLE_PATH = ROOT / MODEL_BUNDLE_PATH

from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.features.group_extractor import build_all_candidate_groups, extract_group_features
from ml.features.embeddings import get_shared_backend

_bundle_cache = None
logger = logging.getLogger("reconlens")


class CandidateLimitError(ValueError):
    """An online demo exceeds the permitted persisted candidate count."""


def _validate_bundle_embedding_backend(expected_backend: str | None, actual_backend: str) -> None:
    if expected_backend is not None and actual_backend != expected_backend:
        raise RuntimeError(
            f"Model artifact expects embedding backend {expected_backend!r}; "
            f"runtime loaded {actual_backend!r}. Set RECONGUARD_EMBEDDING_BACKEND "
            "to the artifact's backend before serving."
        )


def _validate_bundle_embedding_version(expected_version: str | None, actual_version: str | None) -> None:
    if expected_version is not None and actual_version != expected_version:
        raise RuntimeError(
            f"Model artifact expects embedding backend version {expected_version!r}; "
            f"runtime loaded {actual_version!r}."
        )


def _validate_bundle_embedding_fingerprint(expected: dict | None, actual: dict | None) -> None:
    if expected is None:
        return
    if actual is None:
        raise RuntimeError("Model artifact requires a verified local embedding fingerprint, but runtime weights are missing")
    keys = ("backend_name", "package_version", "files_sha256")
    mismatches = {key: (expected.get(key), actual.get(key)) for key in keys
                  if expected.get(key) != actual.get(key)}
    if mismatches:
        raise RuntimeError(f"Model artifact embedding fingerprint mismatch: {mismatches}")


def _load_model_bundle():
    global _bundle_cache
    if _bundle_cache is None:
        from backend.app.security import production
        artifact = MODEL_BUNDLE_PATH
        if production():
            default_path = ROOT / "models/reconguard_a2_realistic_seed42_ngram_v1.joblib"
            resolved = MODEL_BUNDLE_PATH.resolve()
            if resolved.parent != (ROOT / "models").resolve() or resolved.suffix != ".joblib":
                raise RuntimeError("Model artifact path must be a .joblib file in the repository models directory")
            expected = os.getenv("RECONGUARD_MODEL_SHA256")
            if not expected and resolved == default_path.resolve():
                expected = "eef23d0be4061efc80b79ae7fea8314dec501943a42d91a53698f055fbdd850b"
            if not expected:
                raise RuntimeError("Model artifact checksum missing or invalid")
            data = resolved.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected.lower():
                raise RuntimeError("Model artifact checksum missing or invalid")
            artifact = io.BytesIO(data)
        _bundle_cache = joblib.load(artifact)
        expected_backend = _bundle_cache.get("embedding_backend")
        expected_version = _bundle_cache.get("embedding_backend_version")
        expected_fingerprint = _bundle_cache.get("embedding_backend_fingerprint")
        if expected_backend is not None or expected_version is not None or expected_fingerprint is not None:
            actual_backend = get_shared_backend().backend_name
            try:
                if expected_fingerprint is not None and actual_backend != expected_fingerprint.get("backend_name"):
                    raise RuntimeError("Model artifact requires verified MiniLM weights, but the local cached model is missing or could not be loaded; downloads are disabled")
                _validate_bundle_embedding_backend(expected_backend, actual_backend)
                _validate_bundle_embedding_version(expected_version, get_shared_backend().backend_version)
                _validate_bundle_embedding_fingerprint(expected_fingerprint,
                    getattr(get_shared_backend(), "fingerprint", None))
            except RuntimeError:
                _bundle_cache = None
                raise
    return _bundle_cache


def get_high_competition_threshold() -> float:
    """Return the TRAIN-derived operational threshold from active artifact metadata."""
    bundle = _load_model_bundle()
    risk_policy = bundle.get("risk_policy") or {}
    return float(risk_policy.get("high_competition_threshold", 5))


def score_candidate_features(feature_df: pd.DataFrame, bundle: dict | None = None,
                             stage_timings: dict[str, float] | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Run the production A2 feature-column ordering and scoring path."""
    bundle = bundle or _load_model_bundle()
    feature_cols = bundle["feature_cols"]
    frame = feature_df.copy()
    for col in feature_cols:
        if col not in frame.columns:
            frame[col] = 0
    x = frame[feature_cols].to_numpy(dtype=float)
    start = time.perf_counter()
    raw_probability = bundle["model"].predict_proba(x)[:, 1]
    calibrated_probability = bundle["calibrator"].predict_proba(x)[:, 1]
    if stage_timings is not None:
        stage_timings["model_scoring"] = stage_timings.get("model_scoring", 0.0) + time.perf_counter() - start
    start = time.perf_counter()
    contributions = bundle["model"].booster_.predict(x, pred_contrib=True)
    if stage_timings is not None:
        elapsed = time.perf_counter() - start
        stage_timings["evidence_shap"] = stage_timings.get("evidence_shap", 0.0) + elapsed
        stage_timings["shap_computation_seconds"] = stage_timings.get("shap_computation_seconds", 0.0) + elapsed
    policy = bundle["threshold_policy"]
    return raw_probability, calibrated_probability, contributions, policy


def _evidence_strength(contribution: float) -> str:
    a = abs(contribution)
    if a >= 1.5:
        return "strong"
    if a >= 0.5:
        return "moderate"
    return "weak"


def _evidence_direction(feature_name: str, contribution: float) -> str:
    if feature_name == "competing_candidate_count" and contribution < 0:
        return "creates_ambiguity"
    return "supports_match" if contribution > 0 else "weakens_match"


def _sanitize_records(records: list[dict]) -> list[dict]:
    """Replace NaN with None before these records ever reach a JSON column.
    Root cause this guards against: pandas reads an empty CSV cell (e.g. a
    genuinely missing reference_id) as float NaN, not an empty string.
    Python's json.dumps happily serializes NaN by default, but that's not
    valid JSON per RFC 8259 — Postgres' JSON column type correctly rejects
    it, which is what surfaced this while running the first real batch
    (see ARCHITECTURE.md "Important Failures").
    """
    clean = []
    for r in records:
        clean.append({k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()})
    return clean


def process_batch(db: Session, ledger_records: list[dict], settlement_records: list[dict],
                  stage_timings: dict[str, float] | None = None, *, workspace_id: str = "legacy",
                  max_candidates: int | None = None) -> Batch:
    """Own the transaction, including rollback on unexpected failures."""
    try:
        return _process_batch(db, ledger_records, settlement_records, stage_timings,
                              workspace_id=workspace_id, max_candidates=max_candidates)
    except Exception:
        db.rollback()
        raise


def _process_batch(db: Session, ledger_records: list[dict], settlement_records: list[dict],
                   stage_timings: dict[str, float] | None = None, *, workspace_id: str,
                   max_candidates: int | None = None) -> Batch:
    """ledger_records / settlement_records: lists of dicts matching the
    public CSV schema (ledger_id/vendor_name/amount/txn_date/reference_id/
    description, and settlement_id/... respectively).
    """
    def add_time(name: str, started: float) -> None:
        if stage_timings is not None:
            stage_timings[name] = stage_timings.get(name, 0.0) + time.perf_counter() - started

    def db_write(stage: str, method, *args, **kwargs):
        start = time.perf_counter()
        try:
            return method(*args, **kwargs)
        finally:
            if stage_timings is not None:
                elapsed = time.perf_counter() - start
                stage_timings["db_writes"] = stage_timings.get("db_writes", 0.0) + elapsed
                stage_timings[stage] = stage_timings.get(stage, 0.0) + elapsed

    def emit_event(*args, **kwargs):
        started = time.perf_counter()
        try:
            kwargs.setdefault("flush", False)
            kwargs["event_sink"] = audit_rows
            return record_event(db, *args, **kwargs)
        finally:
            add_time("audit_event_api_seconds", started)

    audit_rows: list[dict] = []

    def persist_failed_batch(error: Exception, stage: str) -> Batch:
        """Output writes are inside a savepoint. Keep the claimed batch row."""
        batch.status = "FAILED"
        batch.summary = None
        batch.completed_at = None
        batch.failure_reason = f"Processing failed during {stage}."
        logger.error(json.dumps({"event": "batch_failed", "stage": stage, "error_type": type(error).__name__}))
        failure_events = list(audit_rows[:startup_audit_count])
        record_event(
            db, "BATCH", active_batch_id, "PROCESSING_FAILED", actor_type="SYSTEM",
            previous_state="PROCESSING", new_state="FAILED",
            payload={"stage": stage, "error": batch.failure_reason},
            flush=False, event_sink=failure_events,
        )
        insert_batch_events(db, active_batch_id, failure_events, stage_timings=stage_timings)
        db.commit()
        return batch

    prep_started = time.perf_counter()
    ledger_records = _sanitize_records(ledger_records)
    settlement_records = _sanitize_records(settlement_records)
    batch_hash = compute_batch_hash(ledger_records, settlement_records)
    add_time("input_preparation_seconds", prep_started)

    query_started = time.perf_counter()
    existing = (db.query(Batch).filter(Batch.workspace_id == workspace_id, Batch.batch_hash == batch_hash)
                .with_for_update().populate_existing().first())
    add_time("idempotency_query_seconds", query_started)
    if existing is not None and existing.status != "FAILED":
        emit_event("BATCH", existing.id, "DUPLICATE_SUBMISSION_DETECTED", actor_type="SYSTEM",
                   payload={"batch_hash": batch_hash, "original_status": existing.status})
        insert_batch_events(db, existing.id, audit_rows, stage_timings=stage_timings)
        db_write("orm_commit_seconds", db.commit)
        return existing

    batch_setup_started = time.perf_counter()
    batch_created_at = datetime.now(timezone.utc)
    if existing is not None:
        batch = existing
        if (db.query(SourceRecord).filter_by(batch_id=batch.id).first()
                or db.query(ReconciliationDecision).filter_by(batch_id=batch.id).first()):
            raise RuntimeError("Failed batch contains outputs; manual recovery required")
        batch.status = "CREATED"
        batch.failure_reason = None
        batch.summary = None
        batch.completed_at = None
        emit_event("BATCH", batch.id, "BATCH_RETRY_STARTED", actor_type="SYSTEM",
                   previous_state="FAILED", new_state="CREATED")
    else:
        batch = Batch(
            id=_new_batch_id("BATCH"), created_at=batch_created_at,
            status="CREATED", batch_hash=batch_hash, workspace_id=workspace_id,
            n_ledger_records=len(ledger_records), n_settlement_records=len(settlement_records),
        )
        db.add(batch)
        try:
            # Claim the unique workspace/hash before expensive inference. PostgreSQL
            # waits for a competing insert to commit or roll back.
            db.flush()
        except IntegrityError:
            db.rollback()
            winner = db.query(Batch).filter_by(workspace_id=workspace_id, batch_hash=batch_hash).first()
            if winner is None:
                raise
            return _process_batch(db, ledger_records, settlement_records, stage_timings,
                                  workspace_id=workspace_id, max_candidates=max_candidates)
        emit_event("BATCH", batch.id, "BATCH_CREATED", actor_type="SYSTEM",
                   previous_state=None, new_state="CREATED",
                   payload={"n_ledger": len(ledger_records), "n_settlement": len(settlement_records)})
    active_batch_id = batch.id

    t0 = time.time()

    try:
        started = time.perf_counter()
        batch.status = transition_batch(batch.status, "PROCESSING")
        add_time("batch_status_transition_seconds", started)
        emit_event("BATCH", active_batch_id, "PROCESSING_STARTED", actor_type="SYSTEM",
                   previous_state="CREATED", new_state="PROCESSING")
        startup_audit_count = len(audit_rows)
        add_time("batch_setup_seconds", batch_setup_started)

        source_started = time.perf_counter()
        source_rows = []
        for r in ledger_records:
            source_rows.append({"id": r["ledger_id"], "batch_id": active_batch_id,
                                "record_type": "LEDGER", "public_id": r["ledger_id"], "raw_data": r})
        for r in settlement_records:
            source_rows.append({"id": r["settlement_id"], "batch_id": active_batch_id,
                                "record_type": "SETTLEMENT", "public_id": r["settlement_id"], "raw_data": r})
        add_time("source_record_persistence_seconds", source_started)

        started = time.perf_counter()
        ledger_df = pd.DataFrame(ledger_records)
        settlement_df = pd.DataFrame(settlement_records)
        ledger_idx = ledger_df.set_index("ledger_id")
        settlement_idx = settlement_df.set_index("settlement_id")
        add_time("dataframe_preparation_seconds", started)

        start = time.perf_counter()
        v1_pairs = blocking_v1(ledger_df, settlement_df)
        if stage_timings is not None:
            stage_timings["blocking_v1"] = stage_timings.get("blocking_v1", 0.0) + time.perf_counter() - start
        start = time.perf_counter()
        v2_structural = generate_structural_candidates(ledger_df, settlement_df)
        if stage_timings is not None:
            stage_timings["blocking_v2"] = stage_timings.get("blocking_v2", 0.0) + time.perf_counter() - start
        started = time.perf_counter()
        groups = build_all_candidate_groups(v1_pairs, v2_structural)
        if max_candidates is not None and len(groups) > max_candidates:
            raise CandidateLimitError("Too many candidate relationships. Split the batch.")
        add_time("candidate_group_assembly_seconds", started)

        has_description = "description" in ledger_df.columns and "description" in settlement_df.columns
        start = time.perf_counter()
        feature_df, _ = extract_group_features(groups, ledger_idx, settlement_idx, has_description)
        if stage_timings is not None:
            stage_timings["feature_extraction"] = stage_timings.get("feature_extraction", 0.0) + time.perf_counter() - start

        bundle = _load_model_bundle()
        feature_cols = bundle["feature_cols"]
        raw_proba, calibrated_proba, contrib_matrix, policy = score_candidate_features(
            feature_df, bundle, stage_timings=stage_timings)
        high_t, low_t = policy["high_threshold"], policy["low_threshold"]
        competition_t = float((bundle.get("risk_policy") or {}).get("high_competition_threshold", 5))

    except CandidateLimitError:
        raise
    except Exception as e:
        return persist_failed_batch(e, "candidate_generation_or_inference")

    counts = {"HIGH_CONFIDENCE_MATCH": 0, "NEEDS_REVIEW": 0, "LIKELY_NO_MATCH": 0,
              "one_to_many": 0, "many_to_one": 0, "risk_flagged": 0, "failed_candidates": 0}

    accumulator = FinancialAccumulator(ledger_records, settlement_records)
    decision_rows: list[dict] = []
    evidence_rows: list[dict] = []
    review_rows: list[dict] = []
    exception_rows: list[dict] = []

    candidate_loop_started = time.perf_counter()
    for i, group in enumerate(groups):
        row = feature_df.iloc[i]
        decision_count_before = len(decision_rows)
        evidence_count_before = len(evidence_rows)
        review_count_before = len(review_rows)
        exception_count_before = len(exception_rows)
        audit_count_before = len(audit_rows)
        try:
            p_raw, p_cal = float(raw_proba[i]), float(calibrated_proba[i])
            decision_label = ("HIGH_CONFIDENCE_MATCH" if p_cal >= high_t
                               else "LIKELY_NO_MATCH" if p_cal < low_t else "NEEDS_REVIEW")
            risk_started = time.perf_counter()
            risk_flags = compute_risk_flags(row.to_dict(), group.relationship_type_candidate,
                                            competition_t)
            add_time("risk_flags_seconds", risk_started)

            decision_started = time.perf_counter()
            decision = ReconciliationDecision(
                id=_new_decision_id(), batch_id=active_batch_id,
                ledger_record_ids=list(group.ledger_ids), settlement_record_ids=list(group.settlement_ids),
                relationship_type=group.relationship_type_candidate,
                model_name="lightgbm", model_version=bundle["feature_schema_version"],
                raw_probability=p_raw, calibrated_probability=p_cal,
                high_threshold=high_t, low_threshold=low_t,
                decision=decision_label, workflow_state="PROCESSING",
                risk_flags=risk_flags, created_at=datetime.now(timezone.utc),
            )
            add_time("decision_orm_construction_seconds", decision_started)

            emit_event("DECISION", decision.id, "MODEL_EVALUATED", actor_type="MODEL",
                       actor_id=f"{decision.model_name}:{decision.model_version}",
                       payload={"raw_probability": p_raw, "calibrated_probability": p_cal,
                                 "high_threshold": high_t, "low_threshold": low_t,
                                 "decision": decision_label, "relationship_type": group.relationship_type_candidate,
                                 "risk_flags": risk_flags})

            evidence_started = time.perf_counter()
            contrib = contrib_matrix[i][:-1]
            ranked = sorted(zip(feature_cols, contrib), key=lambda x: abs(x[1]), reverse=True)[:5]
            evidence_build_started = time.perf_counter()
            for fname, c in ranked:
                evidence_rows.append({
                    "decision_id": decision.id, "feature_name": fname, "feature_value": float(row[fname]),
                    "evidence_direction": _evidence_direction(fname, c),
                    "evidence_strength": _evidence_strength(c), "contribution": float(c),
                })
            add_time("evidence_row_construction_seconds", evidence_build_started)
            if stage_timings is not None:
                elapsed = time.perf_counter() - evidence_started
                stage_timings["evidence_shap"] = stage_timings.get("evidence_shap", 0.0) + elapsed
                stage_timings["evidence_row_preparation_seconds"] = stage_timings.get("evidence_row_preparation_seconds", 0.0) + elapsed

            if decision_label == "HIGH_CONFIDENCE_MATCH":
                decision.workflow_state = transition(decision.workflow_state, "AUTO_MATCHED")
                emit_event("DECISION", decision.id, "AUTO_MATCH_CREATED", actor_type="SYSTEM",
                            previous_state="PROCESSING", new_state="AUTO_MATCHED")
                counts["HIGH_CONFIDENCE_MATCH"] += 1

            elif decision_label == "NEEDS_REVIEW":
                decision.workflow_state = transition(decision.workflow_state, "NEEDS_REVIEW")
                task_started = time.perf_counter()
                review = ReviewTask(
                    id=_new_review_id(),
                    decision_id=decision.id, status="OPEN", relationship_type=decision.relationship_type,
                    calibrated_probability=p_cal, risk_flags=risk_flags,
                    evidence_snapshot=[{"feature": f, "value": float(row[f]), "contribution": float(c)} for f, c in ranked],
                    created_at=datetime.now(timezone.utc),
                )
                review_rows.append({
                    "id": review.id, "decision_id": review.decision_id, "status": review.status,
                    "relationship_type": review.relationship_type,
                    "calibrated_probability": review.calibrated_probability,
                    "risk_flags": review.risk_flags, "evidence_snapshot": review.evidence_snapshot,
                    "assigned_reviewer": None, "created_at": review.created_at, "resolved_at": None,
                })
                add_time("review_task_construction_seconds", task_started)
                emit_event("DECISION", decision.id, "REVIEW_TASK_CREATED", actor_type="SYSTEM",
                            previous_state="PROCESSING", new_state="NEEDS_REVIEW")
                counts["NEEDS_REVIEW"] += 1

            else:  # LIKELY_NO_MATCH
                decision.workflow_state = transition(decision.workflow_state, "LIKELY_NO_MATCH")
                decision.workflow_state = transition(decision.workflow_state, "EXCEPTION")
                exception_started = time.perf_counter()
                category = classify_exception(row.to_dict(), competition_t)
                exc = ExceptionRecord(
                    id=_new_exception_id(),
                    decision_id=decision.id, category=category,
                    reason=risk_explanation(category, decision.relationship_type, competition_t) if category in
                           ("HIGH_COMPETITION", "STRUCTURAL_AMBIGUITY") else
                           f"Calibrated match probability ({p_cal:.3f}) fell below the review threshold ({low_t}).",
                    evidence_snapshot=[{"feature": f, "value": float(row[f]), "contribution": float(c)} for f, c in ranked],
                    created_at=datetime.now(timezone.utc),
                )
                exception_rows.append({
                    "id": exc.id, "decision_id": exc.decision_id,
                    "category": exc.category, "reason": exc.reason,
                    "evidence_snapshot": exc.evidence_snapshot, "created_at": exc.created_at,
                })
                add_time("exception_record_construction_seconds", exception_started)
                emit_event("DECISION", decision.id, "EXCEPTION_CREATED", actor_type="SYSTEM",
                            previous_state="PROCESSING", new_state="EXCEPTION",
                            payload={"category": category})
                counts["LIKELY_NO_MATCH"] += 1

            if group.relationship_type_candidate == "one_to_many":
                counts["one_to_many"] += 1
            if group.relationship_type_candidate == "many_to_one":
                counts["many_to_one"] += 1
            if risk_flags:
                counts["risk_flagged"] += 1

            decision_rows.append({
                "id": decision.id, "batch_id": decision.batch_id,
                "ledger_record_ids": decision.ledger_record_ids,
                "settlement_record_ids": decision.settlement_record_ids,
                "relationship_type": decision.relationship_type,
                "model_name": decision.model_name, "model_version": decision.model_version,
                "raw_probability": decision.raw_probability,
                "calibrated_probability": decision.calibrated_probability,
                "high_threshold": decision.high_threshold, "low_threshold": decision.low_threshold,
                "decision": decision.decision, "workflow_state": decision.workflow_state,
                "risk_flags": decision.risk_flags, "created_at": decision.created_at,
            })

            financial_started = time.perf_counter()
            accumulator.record_candidate_outcome(
                ledger_ids=group.ledger_ids,
                settlement_ids=group.settlement_ids,
                outcome=decision_label,
            )
            add_time("financial_aggregation_seconds", financial_started)

        except Exception as e:
            del decision_rows[decision_count_before:]
            del evidence_rows[evidence_count_before:]
            del review_rows[review_count_before:]
            del exception_rows[exception_count_before:]
            del audit_rows[audit_count_before:]
            emit_event("BATCH", active_batch_id, "CANDIDATE_PROCESSING_FAILED", actor_type="SYSTEM",
                       payload={"candidate_index": i, "error": f"{type(e).__name__}: {e}"})
            counts["failed_candidates"] += 1
    add_time("candidate_processing_loop_seconds", candidate_loop_started)

    started = time.perf_counter()
    financial_summary = accumulator.compute_summary()

    batch.status = transition_batch(batch.status, "COMPLETED")
    batch.summary = {
        "total_records": len(ledger_records) + len(settlement_records),
        "candidates_generated": len(groups),
        "high_confidence_matches": counts["HIGH_CONFIDENCE_MATCH"],
        "needs_review": counts["NEEDS_REVIEW"],
        "likely_no_match": counts["LIKELY_NO_MATCH"],
        "exceptions": counts["LIKELY_NO_MATCH"],
        "structural_matches": counts["one_to_many"] + counts["many_to_one"],
        "one_to_many_matches": counts["one_to_many"],
        "many_to_one_matches": counts["many_to_one"],
        "risk_flagged_decisions": counts["risk_flagged"],
        "failed_candidates": counts["failed_candidates"],
        "processing_time_seconds": round(time.time() - t0, 3),
        "financials": financial_summary.to_dict(),
    }
    import datetime as _dt
    batch.completed_at = _dt.datetime.now(_dt.timezone.utc)
    emit_event("BATCH", active_batch_id, "BATCH_COMPLETED", actor_type="SYSTEM",
               previous_state="PROCESSING", new_state="COMPLETED", payload=batch.summary)
    persistence_started = time.perf_counter()
    try:
        with db.begin_nested():
            db_write("orm_flush_seconds", db.flush)
            bulk_insert_rows(db, SourceRecord, source_rows, stage_timings=stage_timings)
            bulk_insert_rows(db, ReconciliationDecision, decision_rows, stage_timings=stage_timings)
            bulk_insert_rows(db, EvidenceRecord, evidence_rows, stage_timings=stage_timings)
            bulk_insert_rows(db, ReviewTask, review_rows, stage_timings=stage_timings)
            bulk_insert_rows(db, ExceptionRecord, exception_rows, stage_timings=stage_timings)
            insert_batch_events(db, active_batch_id, audit_rows, stage_timings=stage_timings)
    except Exception as e:
        add_time("persistence_savepoint_seconds", persistence_started)
        return persist_failed_batch(e, "bulk_persistence")
    add_time("persistence_savepoint_seconds", persistence_started)
    db_write("orm_commit_seconds", db.commit)
    add_time("batch_finalization_seconds", started)

    return batch
