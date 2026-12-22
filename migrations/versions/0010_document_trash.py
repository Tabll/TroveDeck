"""Explicit document trash, resumable purges and scan fencing.

Revision: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("libraries", sa.Column("scan_generation", sa.Integer(), nullable=False, server_default="0"))
    op.add_column(
        "documents", sa.Column("lifecycle_version", sa.Integer(), nullable=False, server_default="1")
    )
    for name in ("trashed_at", "purge_requested_at", "purge_after_at"):
        op.add_column("documents", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("documents", sa.Column("purge_error", sa.String(80), nullable=True))
    op.create_index("ix_documents_trashed_at", "documents", ["trashed_at"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM documents WHERE trashed_at IS NOT NULL)")):
        raise RuntimeError("Restore or finish purging all trashed documents before downgrading")
    op.drop_index("ix_documents_trashed_at", "documents")
    for name in ("purge_error", "purge_after_at", "purge_requested_at", "trashed_at", "lifecycle_version"):
        op.drop_column("documents", name)
    op.drop_column("libraries", "scan_generation")
