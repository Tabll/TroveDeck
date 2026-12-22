"""Account appearance mode; existing accounts retain their light palette."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("theme_mode", sa.String(6), nullable=False, server_default="light"))


def downgrade():
    op.drop_column("users", "theme_mode")
