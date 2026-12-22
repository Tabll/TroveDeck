"""Document navigation and explicit retrieval policy, preserving existing documents."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("libraries", sa.Column("description", sa.String(600), nullable=False, server_default=""))
    op.add_column("libraries", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("documents", sa.Column("parent_id", sa.String(36)))
    op.create_foreign_key("fk_documents_parent", "documents", "documents", ["parent_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_documents_parent_id", "documents", ["parent_id"])
    op.add_column("documents", sa.Column("labels", sa.dialects.postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("documents", sa.Column("favorite", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("documents", sa.Column("search_enabled", sa.Boolean(), nullable=False, server_default="true"))
    op.create_index("ix_documents_search_enabled", "documents", ["search_enabled"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM documents WHERE NOT search_enabled)")):
        raise RuntimeError("Explicitly resolve non-retrievable documents before removing their policy")
    op.drop_index("ix_documents_search_enabled", "documents")
    op.drop_index("ix_documents_parent_id", "documents")
    op.drop_constraint("fk_documents_parent", "documents", type_="foreignkey")
    for name in ("search_enabled", "favorite", "labels", "parent_id"):
        op.drop_column("documents", name)
    for name in ("version", "description"):
        op.drop_column("libraries", name)
