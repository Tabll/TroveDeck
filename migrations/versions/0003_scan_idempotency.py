"""Deduplicate healthy source scan reports."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("libraries", sa.Column("last_scan_id", sa.String(36), nullable=True))


def downgrade():
    op.drop_column("libraries", "last_scan_id")
