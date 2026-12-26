"""Backfill deterministic stored-ID order; original causal order is unknown."""
from alembic import op
import sqlalchemy as sa

revision = "d52f9a1b2302"
down_revision = "c41d8e9a1201"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("batches", sa.Column("audit_sequence", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("audit_events") as batch:
        batch.add_column(sa.Column("batch_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("sequence_number", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_audit_batch", "batches", ["batch_id"], ["id"])
    # Unresolvable historical events remain unscoped. Never invent a batch.
    op.execute("""
        UPDATE audit_events SET batch_id = CASE
          WHEN entity_type = 'BATCH' THEN
            (SELECT b.id FROM batches b WHERE b.id = audit_events.entity_id)
          WHEN entity_type = 'DECISION' THEN
            (SELECT d.batch_id FROM decisions d WHERE d.id = audit_events.entity_id)
          WHEN entity_type = 'REVIEW' THEN
            (SELECT d.batch_id FROM review_tasks r JOIN decisions d ON d.id = r.decision_id
             WHERE r.id = audit_events.entity_id)
          WHEN entity_type = 'EXCEPTION' THEN
            (SELECT d.batch_id FROM exception_records e JOIN decisions d ON d.id = e.decision_id
             WHERE e.id = audit_events.entity_id)
          ELSE NULL END
    """)
    op.execute("""
        WITH ranked AS (
          SELECT id, ROW_NUMBER() OVER (PARTITION BY batch_id ORDER BY id) AS n
          FROM audit_events WHERE batch_id IS NOT NULL
        )
        UPDATE audit_events SET sequence_number = (SELECT n FROM ranked WHERE ranked.id = audit_events.id)
        WHERE batch_id IS NOT NULL
    """)
    op.execute("""
        UPDATE batches SET audit_sequence =
          (SELECT COALESCE(MAX(sequence_number), 0) FROM audit_events WHERE batch_id = batches.id)
    """)
    with op.batch_alter_table("audit_events") as batch:
        batch.create_unique_constraint("uq_audit_batch_sequence", ["batch_id", "sequence_number"])
        batch.create_check_constraint("ck_audit_sequence",
            "(batch_id IS NULL AND sequence_number IS NULL) OR "
            "(batch_id IS NOT NULL AND sequence_number IS NOT NULL AND sequence_number > 0)")


def downgrade():
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_constraint("ck_audit_sequence", type_="check")
        batch.drop_constraint("uq_audit_batch_sequence", type_="unique")
        batch.drop_constraint("fk_audit_batch", type_="foreignkey")
        batch.drop_column("sequence_number")
        batch.drop_column("batch_id")
    op.drop_column("batches", "audit_sequence")
