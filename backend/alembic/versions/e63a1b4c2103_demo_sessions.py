"""Register expiring demo workspaces for bounded cleanup."""
from alembic import op
import sqlalchemy as sa

revision = "e63a1b4c2103"
down_revision = "d52f9a1b2302"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("demo_sessions", sa.Column("workspace_id", sa.String(), primary_key=True),
                    sa.Column("subject", sa.String(), nullable=False),
                    sa.Column("expires_at", sa.DateTime(), nullable=False))
    op.create_index("ix_demo_sessions_expires_at", "demo_sessions", ["expires_at"])


def downgrade():
    op.drop_index("ix_demo_sessions_expires_at", table_name="demo_sessions")
    op.drop_table("demo_sessions")
