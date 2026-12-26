"""Scope batches and source identifiers to workspaces and batches."""
from alembic import op
import sqlalchemy as sa

revision = "c41d8e9a1201"
down_revision = "b8fdedb0fbb5"
branch_labels = None
depends_on = None


def upgrade():
    # Existing records remain in a private legacy workspace.
    with op.batch_alter_table("batches") as batch:
        batch.add_column(sa.Column("workspace_id", sa.String(), nullable=False, server_default="legacy"))
        batch.drop_index("ix_batches_batch_hash")
        batch.create_index("ix_batches_workspace_id", ["workspace_id"])
        batch.create_unique_constraint("uq_batches_workspace_hash", ["workspace_id", "batch_hash"])
    convention = {"pk": "pk_%(table_name)s"}
    old_pk = sa.inspect(op.get_bind()).get_pk_constraint("source_records")["name"] or "pk_source_records"
    with op.batch_alter_table("source_records", naming_convention=convention) as batch:
        batch.drop_constraint(old_pk, type_="primary")
        batch.create_primary_key("pk_source_records", ["id", "batch_id"])


def downgrade():
    # Downgrade requires globally unique hashes and source IDs.
    convention = {"pk": "pk_%(table_name)s"}
    with op.batch_alter_table("source_records", naming_convention=convention) as batch:
        batch.drop_constraint("pk_source_records", type_="primary")
        batch.create_primary_key("pk_source_records", ["id"])
    with op.batch_alter_table("batches") as batch:
        batch.drop_constraint("uq_batches_workspace_hash", type_="unique")
        batch.drop_index("ix_batches_workspace_id")
        batch.drop_column("workspace_id")
        batch.create_index("ix_batches_batch_hash", ["batch_hash"], unique=True)
