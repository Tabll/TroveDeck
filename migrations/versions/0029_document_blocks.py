"""Published block identities, links, template snapshots and paragraph proposals."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("article_drafts", sa.Column("block_plan", JSONB))
    op.add_column("document_versions", sa.Column("block_map", JSONB))
    op.create_table(
        "document_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("block_id", sa.String(36), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("target_block_id", sa.String(36)),
        sa.Column("embedded", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    for column in ("document_id", "target_id"):
        op.create_index("ix_document_links_" + column, "document_links", [column])
    op.create_table(
        "page_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column(
            "library_id", sa.String(36), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("variables", JSONB, nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_page_templates_library_id", "page_templates", ["library_id"])
    op.create_table(
        "template_uses",
        sa.Column(
            "draft_id",
            sa.String(36),
            sa.ForeignKey("article_drafts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("template_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("properties", JSONB, nullable=False),
    )
    op.create_index("ix_template_uses_template_id", "template_uses", ["template_id"])
    op.alter_column("assistant_artifacts", "run_id", nullable=True)
    op.create_check_constraint(
        "ck_artifact_origin", "assistant_artifacts", "run_id IS NOT NULL OR kind = 'paragraphs'"
    )
    op.add_column(
        "assistant_artifacts",
        sa.Column("target_document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE")),
    )
    op.create_index(
        "ix_assistant_artifacts_target_document_id", "assistant_artifacts", ["target_document_id"]
    )


def downgrade():
    if op.get_bind().scalar(
        sa.text("""
        SELECT EXISTS(SELECT 1 FROM document_versions WHERE block_map IS NOT NULL)
        OR EXISTS(SELECT 1 FROM article_drafts WHERE block_plan IS NOT NULL)
        OR EXISTS(SELECT 1 FROM document_links) OR EXISTS(SELECT 1 FROM page_templates)
        OR EXISTS(SELECT 1 FROM template_uses) OR EXISTS(SELECT 1 FROM assistant_artifacts WHERE kind = 'paragraphs')
    """)
    ):
        raise RuntimeError("Restore a reviewed checkpoint before discarding document blocks or proposals")
    op.drop_column("assistant_artifacts", "target_document_id")
    op.drop_constraint("ck_artifact_origin", "assistant_artifacts")
    op.alter_column("assistant_artifacts", "run_id", nullable=False)
    for table in ("template_uses", "page_templates", "document_links"):
        op.drop_table(table)
    op.drop_column("document_versions", "block_map")
    op.drop_column("article_drafts", "block_plan")
