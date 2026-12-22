"""Bounded, private conversation images; existing conversations remain text-only."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE assistant_runs ADD COLUMN images JSONB NOT NULL DEFAULT '[]'::jsonb")
    op.execute("""
        CREATE TABLE assistant_images (
            id VARCHAR(36) PRIMARY KEY,
            owner_id VARCHAR(36) NOT NULL REFERENCES users(id),
            run_id VARCHAR(36) REFERENCES assistant_runs(id),
            name VARCHAR(160) NOT NULL,
            mime VARCHAR(32) NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            size INTEGER NOT NULL,
            source_hash VARCHAR(64) NOT NULL,
            content BYTEA NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_assistant_images_owner_id ON assistant_images(owner_id)")
    op.execute("CREATE INDEX ix_assistant_images_run_id ON assistant_images(run_id)")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM assistant_images)")):
        raise RuntimeError("Conversation images require a reviewed retirement before downgrade")
    op.execute("DROP TABLE assistant_images")
    op.execute("ALTER TABLE assistant_runs DROP COLUMN images")
