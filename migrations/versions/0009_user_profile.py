"""Add editable personal profiles and built-in avatars.

Revision: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("display_name", sa.String(80), nullable=False, server_default=""))
    op.add_column("users", sa.Column("avatar_icon", sa.String(24), nullable=False, server_default="user"))
    op.add_column("users", sa.Column("avatar_color", sa.String(24), nullable=False, server_default="sage"))
    op.add_column("users", sa.Column("profile_version", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    for name in ("profile_version", "avatar_color", "avatar_icon", "display_name"):
        op.drop_column("users", name)
