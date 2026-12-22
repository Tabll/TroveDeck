"""Cloud embedding profiles and fenced shadow-index rebuilds."""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE vault.embedding_profiles (
 id VARCHAR(36) PRIMARY KEY, name VARCHAR(100) NOT NULL, config JSONB NOT NULL,
 version INTEGER NOT NULL, tested_version INTEGER, tested_at TIMESTAMPTZ,
 vault_id VARCHAR(36) NOT NULL REFERENCES vault.vaults(id), key_id VARCHAR(36) NOT NULL,
 nonce BYTEA NOT NULL, ciphertext BYTEA NOT NULL, updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE embedding_bindings (
 scope VARCHAR(16) PRIMARY KEY, current JSONB NOT NULL, version INTEGER NOT NULL,
 migration_id VARCHAR(36), cloud_enabled BOOLEAN NOT NULL
);
CREATE TABLE embedding_migrations (
 id VARCHAR(36) PRIMARY KEY, owner_id VARCHAR(36) NOT NULL REFERENCES users(id),
 source JSONB NOT NULL, destination JSONB NOT NULL, state VARCHAR(24) NOT NULL,
 version INTEGER NOT NULL, error_code VARCHAR(100), created_at TIMESTAMPTZ NOT NULL,
 updated_at TIMESTAMPTZ NOT NULL
);
""")
    op.add_column("jobs", sa.Column("embedding_context", sa.dialects.postgresql.JSONB()))
    op.add_column("jobs", sa.Column("embedding_migration_id", sa.String(36)))
    op.add_column(
        "jobs",
        sa.Column("embedding_usage", sa.dialects.postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index("ix_jobs_embedding_migration_id", "jobs", ["embedding_migration_id"])


def downgrade():
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM embedding_bindings WHERE migration_id IS NOT NULL OR current->>'profile_id' IS NOT NULL OR current->>'collection' != current->>'legacy_collection')"
        )
    ):
        raise RuntimeError("Restore the legacy model and collection before downgrade")
    op.drop_index("ix_jobs_embedding_migration_id", "jobs")
    for column in ("embedding_usage", "embedding_migration_id", "embedding_context"):
        op.drop_column("jobs", column)
    op.drop_table("embedding_migrations")
    op.drop_table("embedding_bindings")
    op.drop_table("embedding_profiles", schema="vault")
