"""Owner-isolated encrypted memories and versioned working context."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    from knowledgecenter.models import (
        AssistantContext, AssistantContextSegment, AssistantMemory,
        AssistantMemorySettings, AssistantPolicy,
    )
    op.add_column("assistant_runs", sa.Column("context_info", JSONB(), nullable=False, server_default="{}"))
    op.add_column("assistant_usage", sa.Column("purpose", sa.String(24), nullable=False, server_default="answer"))
    for model in (AssistantMemorySettings, AssistantMemory, AssistantContext, AssistantContextSegment, AssistantPolicy):
        model.__table__.create(op.get_bind())


def downgrade():
    tables = ("assistant_context_segments", "assistant_contexts", "assistant_memories", "assistant_memory_settings", "assistant_policies")
    for table in tables:
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table})")):
            raise RuntimeError("Memory/context downgrade requires a reviewed retirement and encrypted checkpoint restore")
    for table in tables:
        op.drop_table(table)
    op.drop_column("assistant_usage", "purpose")
    op.drop_column("assistant_runs", "context_info")
