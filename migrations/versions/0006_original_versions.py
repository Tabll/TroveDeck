"""Preserve the original bytes for each newly published immutable document version."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("revisions", sa.Column("content_hash", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("revisions", "content_hash")
