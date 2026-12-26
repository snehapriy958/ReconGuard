"""
ReconGuard — Cross-Batch Portfolio Analytics.

Pure read-only aggregation layer for executive reconciliation metrics,
historical batch trends, and operational backlog counts.

Constraints:
- Strictly read-only: zero database writes, zero audit event emissions.
- Never runs pipeline inference, blocking, or decision recomputation.
- Uses persisted Phase 3 financial summaries as the source of financial truth.
- Computes portfolio rates using aggregate dollar amounts, not averages of percentages.
- Preserves accounting conservation: matched + review + exception == total.
"""

from __future__ import annotations

from typing import Any
from sqlalchemy.orm import Session

from backend.app.models.batch import Batch
from backend.app.models.review import ReviewTask
from backend.app.models.exception import ExceptionRecord


def get_portfolio_analytics(db: Session, workspace_id: str | None = None) -> dict[str, Any]:
    """
    Compute deterministic cross-batch portfolio analytics from persisted batch records.
    """
    batch_query = db.query(Batch)
    if workspace_id is not None:
        batch_query = batch_query.filter(Batch.workspace_id == workspace_id)
    batches = batch_query.order_by(Batch.created_at.asc()).all()

    completed_batches = 0
    processing_batches = 0
    failed_batches = 0

    total_ledger_records = 0
    total_settlement_records = 0

    ledger_total_amount = 0.0
    settlement_total_amount = 0.0
    matched_amount = 0.0
    review_amount = 0.0
    exception_amount = 0.0

    batch_history: list[dict[str, Any]] = []

    for b in batches:
        status = b.status or "UNKNOWN"
        if status == "COMPLETED":
            completed_batches += 1
        elif status in ("PROCESSING", "PENDING", "CREATED"):
            processing_batches += 1
        elif status == "FAILED":
            failed_batches += 1

        total_ledger_records += int(b.n_ledger_records or 0)
        total_settlement_records += int(b.n_settlement_records or 0)

        # Batch item history defaults
        history_item: dict[str, Any] = {
            "batch_id": b.id,
            "status": b.status,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "completed_at": b.completed_at.isoformat() if b.completed_at else None,
            "ledger_record_count": int(b.n_ledger_records or 0),
            "settlement_record_count": int(b.n_settlement_records or 0),
            "total_amount": 0.0,
            "matched_amount": 0.0,
            "review_amount": 0.0,
            "exception_amount": 0.0,
            "matched_rate": 0.0,
            "review_rate": 0.0,
            "exception_rate": 0.0,
        }

        # Financial volume aggregation: completed batches only
        if status == "COMPLETED" and b.summary:
            financials = b.summary.get("financials", {})
            ledger_fin = financials.get("ledger", {})
            settlement_fin = financials.get("settlement", {})

            b_ledger_total = float(ledger_fin.get("total_amount", 0.0) or 0.0)
            b_settlement_total = float(settlement_fin.get("total_amount", 0.0) or 0.0)
            b_matched = float(ledger_fin.get("matched_amount", 0.0) or 0.0)
            b_review = float(ledger_fin.get("review_amount", 0.0) or 0.0)
            b_exception = float(ledger_fin.get("exception_amount", 0.0) or 0.0)

            ledger_total_amount += b_ledger_total
            settlement_total_amount += b_settlement_total
            matched_amount += b_matched
            review_amount += b_review
            exception_amount += b_exception

            history_item["total_amount"] = round(b_ledger_total, 2)
            history_item["matched_amount"] = round(b_matched, 2)
            history_item["review_amount"] = round(b_review, 2)
            history_item["exception_amount"] = round(b_exception, 2)
            history_item["matched_rate"] = round(float(ledger_fin.get("matched_rate", 0.0) or 0.0), 4)
            history_item["review_rate"] = round(float(ledger_fin.get("review_rate", 0.0) or 0.0), 4)
            history_item["exception_rate"] = round(float(ledger_fin.get("exception_rate", 0.0) or 0.0), 4)

        batch_history.append(history_item)

    # Compute portfolio rates from aggregate amounts, not averaging percentages
    if ledger_total_amount > 0:
        matched_rate = round(matched_amount / ledger_total_amount, 4)
        review_rate = round(review_amount / ledger_total_amount, 4)
        exception_rate = round(exception_amount / ledger_total_amount, 4)
    else:
        matched_rate = 0.0
        review_rate = 0.0
        exception_rate = 0.0

    # Backlog and exception counts from existing models
    from backend.app.models.decision import ReconciliationDecision
    reviews = db.query(ReviewTask).filter(ReviewTask.status.in_(["OPEN", "IN_REVIEW"]))
    exceptions = db.query(ExceptionRecord)
    if workspace_id is not None:
        reviews = reviews.join(ReconciliationDecision).join(Batch).filter(Batch.workspace_id == workspace_id)
        exceptions = exceptions.join(ReconciliationDecision).join(Batch).filter(Batch.workspace_id == workspace_id)
    open_review_backlog = reviews.count()
    exception_record_count = exceptions.count()

    return {
        "total_batches": {
            "completed": completed_batches,
            "processing": processing_batches,
            "failed": failed_batches,
            "total": len(batches),
        },
        "total_records": {
            "ledger": total_ledger_records,
            "settlement": total_settlement_records,
        },
        "financial_volume": {
            "ledger_total_amount": round(ledger_total_amount, 2),
            "settlement_total_amount": round(settlement_total_amount, 2),
            "matched_amount": round(matched_amount, 2),
            "review_amount": round(review_amount, 2),
            "exception_amount": round(exception_amount, 2),
            "matched_rate": matched_rate,
            "review_rate": review_rate,
            "exception_rate": exception_rate,
        },
        "open_review_backlog": open_review_backlog,
        "exception_record_count": exception_record_count,
        "batch_history": batch_history,
    }
