"""Scoped sources, verified citations and reviewable assistant results."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("assistant_runs", sa.Column("source_scope", JSONB, nullable=False, server_default="{}"))
    op.create_table("assistant_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("assistant_runs.id"), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("reference", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    for column in ("owner_id", "run_id", "document_id"):
        op.create_index("ix_assistant_sources_" + column, "assistant_sources", [column])
    op.create_table("assistant_artifacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("assistant_runs.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("source_ids", JSONB, nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("byte_size", sa.Integer, nullable=False),
        sa.Column("receipt", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    for column in ("owner_id", "run_id", "state"):
        op.create_index("ix_assistant_artifacts_" + column, "assistant_artifacts", [column])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM assistant_sources) OR EXISTS(SELECT 1 FROM assistant_artifacts)")):
        raise RuntimeError("Restore a reviewed checkpoint before removing assistant results")
    op.drop_table("assistant_artifacts")
    op.drop_table("assistant_sources")
    op.drop_column("assistant_runs", "source_scope")
