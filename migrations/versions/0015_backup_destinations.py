"""Independent encrypted checkpoint destinations and host-owned backup jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("storage_connections", sa.Column("backup_tested_version", sa.Integer()), schema="vault")
    op.execute("""
CREATE TABLE backup_destinations (
    scope VARCHAR(16) PRIMARY KEY,
    mode VARCHAR(16) NOT NULL,
    connection_id VARCHAR(36),
    namespace VARCHAR(100) NOT NULL,
    version INTEGER NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE TABLE backup_jobs (
    id VARCHAR(36) PRIMARY KEY,
    owner_id VARCHAR(36) REFERENCES users(id),
    kind VARCHAR(16) NOT NULL,
    state VARCHAR(16) NOT NULL,
    destination JSONB NOT NULL,
    result JSONB NOT NULL,
    error_code VARCHAR(100),
    version INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX ix_backup_jobs_state ON backup_jobs(state);
""")


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM backup_destinations WHERE mode != 'local')")
    ):
        raise RuntimeError("Retire remote backup configuration before downgrade")
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM backup_jobs WHERE state IN ('queued','running'))")
    ):
        raise RuntimeError("Finish or cancel backup work before downgrade")
    op.drop_table("backup_jobs")
    op.drop_table("backup_destinations")
    op.drop_column("storage_connections", "backup_tested_version", schema="vault")
