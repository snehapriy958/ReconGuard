"""Bounded SQLAlchemy 2.x executemany inserts used by batch processing."""
from __future__ import annotations

from time import perf_counter
from typing import Any

from sqlalchemy import insert
from sqlalchemy.orm import Session


DEFAULT_CHUNK_SIZE = 2_000


def parameter_safe_chunk_size(db: Session, model: type, requested: int) -> int:
    """Bound rows by the dialect's parameter budget, including column defaults.

    This is conservative for executemany drivers that send one row at a time.
    SQLAlchemy may also rewrite inserts into multi-row statements.
    """
    if requested < 1:
        raise ValueError("chunk_size must be positive")
    dialect = db.get_bind().dialect
    budget = getattr(dialect, "insertmanyvalues_max_parameters", None) or 32_700
    columns = max(1, len(model.__table__.columns))
    if budget < columns:
        raise ValueError("Dialect parameter budget cannot accommodate one row")
    return min(requested, budget // columns)


def bulk_insert_rows(
    db: Session,
    model: type,
    rows: list[dict[str, Any]],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    stage_timings: dict[str, float] | None = None,
) -> int:
    """Insert mappings with executemany in bounded chunks; caller owns transaction.

    Returns the number of chunks submitted (and therefore INSERT executions).
    Rows are consumed in input order, which is significant for audit event IDs.
    """
    chunk_size = parameter_safe_chunk_size(db, model, chunk_size)
    if not rows:
        return 0

    started = perf_counter()
    chunks = 0
    # Use the Core Table rather than the ORM-enabled Insert. For tables with
    # generated integer primary keys (notably audit_events), ORM bulk mode may
    # request implicit RETURNING and degrade SQLite to one INSERT per row.
    # Core table inserts keep generated keys server-assigned while preserving
    # executemany batching across dialects.
    statement = insert(model.__table__).inline()
    for offset in range(0, len(rows), chunk_size):
        db.execute(statement, rows[offset : offset + chunk_size])
        chunks += 1
    if stage_timings is not None:
        stage_name = f"bulk_insert_{model.__tablename__}_seconds"
        stage_timings[stage_name] = stage_timings.get(stage_name, 0.0) + perf_counter() - started
    return chunks
