"""Configurable object storage and resumable, explicitly confirmed migrations."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
CREATE TABLE vault.storage_connections (
    id VARCHAR(36) NOT NULL,
    name VARCHAR(100) NOT NULL,
    config JSONB NOT NULL,
    version INTEGER NOT NULL,
    tested_version INTEGER,
    tested_at TIMESTAMP WITH TIME ZONE,
    vault_id VARCHAR(36) NOT NULL,
    key_id VARCHAR(36) NOT NULL,
    nonce BYTEA NOT NULL,
    ciphertext BYTEA NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(vault_id) REFERENCES vault.vaults (id)
)
"""
    )
    op.execute(
        """
CREATE TABLE storage_bindings (
    scope VARCHAR(16) NOT NULL,
    connection_id VARCHAR(36),
    namespace VARCHAR(100) NOT NULL,
    version INTEGER NOT NULL,
    migration_id VARCHAR(36),
    PRIMARY KEY (scope)
)
"""
    )
    op.execute(
        """
CREATE TABLE storage_migrations (
    id VARCHAR(36) NOT NULL,
    owner_id VARCHAR(36) NOT NULL,
    scope VARCHAR(16) NOT NULL,
    source JSONB NOT NULL,
    destination JSONB NOT NULL,
    state VARCHAR(24) NOT NULL,
    phase VARCHAR(24) NOT NULL,
    version INTEGER NOT NULL,
    error_code VARCHAR(100),
    total_files INTEGER NOT NULL,
    total_bytes BIGINT NOT NULL,
    copied_files INTEGER NOT NULL,
    verified_files INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(owner_id) REFERENCES users (id)
)
"""
    )
    op.execute("CREATE INDEX ix_storage_migrations_state ON storage_migrations (state)")
    op.execute(
        """
CREATE TABLE storage_migration_files (
    migration_id VARCHAR(36) NOT NULL,
    path VARCHAR(1024) NOT NULL,
    byte_size BIGINT NOT NULL,
    checksum VARCHAR(64),
    copied BOOLEAN NOT NULL,
    verified BOOLEAN NOT NULL,
    PRIMARY KEY (migration_id, path),
    FOREIGN KEY(migration_id) REFERENCES storage_migrations (id)
)
"""
    )


def downgrade():
    for table in ["vault.storage_connections", "storage_migrations"]:
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError("Storage configuration requires reviewed retirement before downgrade")
    op.execute("DROP TABLE storage_migration_files")
    op.execute("DROP TABLE storage_migrations")
    op.execute("DROP TABLE storage_bindings")
    op.execute("DROP TABLE vault.storage_connections")
