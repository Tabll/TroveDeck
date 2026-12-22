"""Bounded speech transcription and independent duration quotas."""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("speech_charges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("connection_id", sa.String(36), nullable=False),
        sa.Column("connection_version", sa.Integer, nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer, nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("reserved_seconds", sa.Integer, nullable=False),
        sa.Column("charged_seconds", sa.Integer, nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("provider_duration_ms", sa.Integer),
        sa.Column("provider_request_id", sa.String(200)),
        sa.Column("http_status", sa.Integer),
        sa.Column("error_code", sa.String(80)),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("result_text", sa.Text),
        sa.Column("result_expires_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("purpose IN ('assistant', 'admin_test')"),
        sa.CheckConstraint("state IN ('reserved', 'unknown', 'settled', 'adjusted')"),
        sa.CheckConstraint("duration_ms BETWEEN 1 AND 120000 AND reserved_seconds BETWEEN 1 AND 120"),
        sa.CheckConstraint("charged_seconds >= 0 AND charged_seconds <= reserved_seconds"))
    op.create_index("ix_speech_owner_created", "speech_charges", ["owner_id", "created_at"])
    op.create_index("ix_speech_state_created", "speech_charges", ["state", "created_at"])
    op.create_index("ix_speech_charges_result_expires_at", "speech_charges", ["result_expires_at"])
    op.create_index("uq_assistant_speech_connection", "assistant_connections", ["kind"], unique=True,
        schema="vault", postgresql_where=sa.text("kind = 'speech'"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM speech_charges) OR EXISTS(SELECT 1 FROM vault.assistant_connections WHERE kind = 'speech')")):
        raise RuntimeError("Restore a reviewed checkpoint before removing speech recognition")
    op.drop_index("uq_assistant_speech_connection", table_name="assistant_connections", schema="vault")
    op.drop_table("speech_charges")
