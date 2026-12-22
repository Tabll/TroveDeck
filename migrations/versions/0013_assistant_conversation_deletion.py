"""Irreversible conversation deletion fence; accounting identities remain retained."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("assistant_conversations", sa.Column("deleted_at", sa.DateTime(timezone=True)))


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM assistant_conversations WHERE deleted_at IS NOT NULL)")
    ):
        raise RuntimeError("Deleted conversations require a reviewed retirement before downgrade")
    op.drop_column("assistant_conversations", "deleted_at")
