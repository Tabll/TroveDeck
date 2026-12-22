"""Owner-isolated article drafts and parser-independent original versions."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("document_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("byte_size", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("restored_from", sa.String(80)),
        sa.Column("actor_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
    op.create_table("article_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("library_id", sa.String(36), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE")),
        sa.Column("parent_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("search_enabled", sa.Boolean, nullable=False),
        sa.Column("base_hash", sa.String(64)),
        sa.Column("base_version", sa.Integer),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("byte_size", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    for column in ("owner_id", "library_id", "document_id", "state", "updated_at"):
        op.create_index("ix_article_drafts_" + column, "article_drafts", [column])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM article_drafts) OR EXISTS(SELECT 1 FROM document_versions)")):
        raise RuntimeError("Retire article drafts and published history with a reviewed restore before downgrade")
    op.drop_table("article_drafts")
    op.drop_table("document_versions")
