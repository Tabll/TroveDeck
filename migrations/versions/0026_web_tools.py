"""Independent web tools, durable request quotas and external citation snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("web_tool_charges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reference", sa.String(160), nullable=False, unique=True),
        sa.Column("run_id", sa.String(36)),
        sa.Column("connection_id", sa.String(36), nullable=False),
        sa.Column("connection_version", sa.Integer, nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("charged_count", sa.Integer, nullable=False),
        sa.Column("http_status", sa.Integer),
        sa.Column("result_count", sa.Integer),
        sa.Column("error_code", sa.String(80)),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("operation IN ('search', 'fetch')"),
        sa.CheckConstraint("charged_count IN (0, 1)"))
    op.create_index("ix_web_tool_charges_run_id", "web_tool_charges", ["run_id"])
    op.create_index("ix_web_charge_owner_created", "web_tool_charges", ["owner_id", "created_at"])
    op.create_index("ix_web_charge_operation_created", "web_tool_charges", ["operation", "created_at"])
    op.create_index("uq_assistant_web_connection", "assistant_connections", ["kind"], unique=True,
        schema="vault", postgresql_where=sa.text("kind = 'web'"))
    op.alter_column("assistant_sources", "document_id", nullable=True)
    op.create_check_constraint("ck_assistant_source_kind", "assistant_sources",
        "(COALESCE(reference->>'kind', '') = 'web' AND document_id IS NULL) OR (COALESCE(reference->>'kind', '') <> 'web' AND document_id IS NOT NULL)")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM web_tool_charges) OR EXISTS(SELECT 1 FROM assistant_sources WHERE document_id IS NULL) OR EXISTS(SELECT 1 FROM vault.assistant_connections WHERE kind = 'web')")):
        raise RuntimeError("Restore a reviewed checkpoint before removing web tools")
    op.drop_constraint("ck_assistant_source_kind", "assistant_sources")
    op.alter_column("assistant_sources", "document_id", nullable=False)
    op.drop_index("uq_assistant_web_connection", table_name="assistant_connections", schema="vault")
    op.drop_table("web_tool_charges")
