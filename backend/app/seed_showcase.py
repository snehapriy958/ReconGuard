"""Seed the shared read-only showcase once using the normal reconciliation pipeline.

Run after migrations with DATABASE_URL configured. No network access is required.
"""
from contextlib import redirect_stdout
from datetime import date, timedelta
import io
import json
from pathlib import Path
import tempfile

from backend.app.demo_sessions import SHOWCASE_WORKSPACE, processing_slot

SEED = 42
LEDGER_COUNT = 500


def showcase_records(ledger_count=LEDGER_COUNT, *, fictional_merchants=False):
    from ml.data_generation.generate import generate
    from backend.app.csv_validator import validate_and_parse_csv
    with tempfile.TemporaryDirectory(prefix="rg-showcase-") as tmp:
        path = Path(tmp)
        with redirect_stdout(io.StringIO()):
            generate(ledger_count, SEED, path, 1.0, .14, 3, "test", 0,
                     fictional_merchants=fictional_merchants)
        ledger, le = validate_and_parse_csv((path / "ledger.csv").read_bytes(), "ledger")
        settlement, se = validate_and_parse_csv((path / "settlement.csv").read_bytes(), "settlement")
        mapping = json.loads((path / "_hidden_match_map.json").read_text(encoding="utf-8"))
    if le or se:
        raise RuntimeError("Generated showcase failed validation")
    by_id = {r["settlement_id"]: r for r in settlement}
    pairs = [m["settlement_ids"][0] for m in mapping
             if len(m["ledger_ids"]) == len(m["settlement_ids"]) == 1]
    if len(pairs) < 60:
        raise RuntimeError("Insufficient one-to-one examples")
    # Deterministic input variations exercise the existing model and policy.
    removed = set(pairs[:12])
    settlement = [r for r in settlement if r["settlement_id"] not in removed]
    for key in pairs[12:24]:
        by_id[key]["amount"] = round(by_id[key]["amount"] * 1.30, 2)
    for key in pairs[24:36]:
        by_id[key]["txn_date"] = (date.fromisoformat(by_id[key]["txn_date"]) + timedelta(days=10)).isoformat()
    for index, key in enumerate(pairs[36:48]):
        duplicate = dict(by_id[key], settlement_id=f"STL-DEMO-DUP-{index:03d}")
        if index >= 6:
            duplicate["amount"] = round(duplicate["amount"] * 1.002, 2)
        settlement.append(duplicate)
    return ledger, settlement


def seed(db):
    from backend.app.models.batch import Batch
    from backend.app.pipeline import process_batch
    ledger, settlement = showcase_records(fictional_merchants=True)
    from backend.app.idempotency import compute_batch_hash
    expected = compute_batch_hash(ledger, settlement)
    with processing_slot(db):
        existing = db.query(Batch).filter_by(workspace_id=SHOWCASE_WORKSPACE).all()
        if existing:
            # Existing showcases retain their historical records and evidence.
            if len(existing) == 1 and existing[0].batch_hash != expected:
                legacy_ledger, legacy_settlement = showcase_records()
                expected = compute_batch_hash(legacy_ledger, legacy_settlement)
            if len(existing) != 1 or existing[0].batch_hash != expected or existing[0].status != "COMPLETED":
                raise RuntimeError("Existing showcase differs or is incomplete; manual review required")
            return existing[0].id
        batch = process_batch(db, ledger, settlement, workspace_id=SHOWCASE_WORKSPACE)
        if batch.status != "COMPLETED":
            raise RuntimeError(f"Showcase processing failed: {batch.failure_reason}")
        return batch.id


if __name__ == "__main__":
    import os
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        raise SystemExit("Set DATABASE_URL to the migrated PostgreSQL database")
    from backend.app.db import SessionLocal
    with SessionLocal() as session:
        print("Showcase batch:", seed(session))
