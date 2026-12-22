"""Explicit receipt associations, independent of accounting entries."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ledger_attachments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), sa.ForeignKey("transactions.id"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id"), nullable=False),
        sa.UniqueConstraint("transaction_id", "document_id"),
    )
    op.create_index("ix_ledger_attachments_transaction_id", "ledger_attachments", ["transaction_id"])
    op.create_index("ix_ledger_attachments_document_id", "ledger_attachments", ["document_id"])


def downgrade():
    op.drop_table("ledger_attachments")
