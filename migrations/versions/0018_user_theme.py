"""Account-scoped theme colors; preserve the existing default palette."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("theme_color", sa.String(7), nullable=False, server_default="#2d624c"))
    op.add_column("users", sa.Column("theme_version", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    op.drop_column("users", "theme_version")
    op.drop_column("users", "theme_color")
