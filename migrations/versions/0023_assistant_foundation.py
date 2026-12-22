"""Explicit MCP ownership, bounded assistant resources and operational metadata."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE vault.assistant_connections ADD COLUMN owner_id VARCHAR(36)")
    op.execute("ALTER TABLE vault.assistant_connections ADD COLUMN visibility VARCHAR(16) NOT NULL DEFAULT 'private'")
    op.execute("UPDATE vault.assistant_connections c SET owner_id=v.owner_id FROM vault.vaults v WHERE v.id=c.vault_id")
    op.execute("ALTER TABLE vault.assistant_connections ALTER COLUMN owner_id SET NOT NULL")
    op.execute("CREATE INDEX ix_vault_assistant_connections_owner_id ON vault.assistant_connections(owner_id)")
    op.execute("UPDATE vault.assistant_connections SET visibility='shared' WHERE kind='model'")
    # Existing external credentials belong to their vault owner; never silently publish them.
    op.execute("UPDATE vault.assistant_connections SET version=version+1 WHERE kind='mcp'")
    op.execute("ALTER TABLE assistant_runs ADD COLUMN capability_report JSONB NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE assistant_runs ADD COLUMN queued_at TIMESTAMPTZ NOT NULL DEFAULT now()")
    op.execute("UPDATE assistant_runs SET queued_at=created_at")
    op.execute("ALTER TABLE assistant_runs ADD COLUMN started_at TIMESTAMPTZ")
    op.execute("ALTER TABLE assistant_runs ADD COLUMN first_event_at TIMESTAMPTZ")
    op.execute("ALTER TABLE assistant_runs ADD COLUMN error_code VARCHAR(80)")
    op.execute("ALTER TABLE assistant_usage ADD COLUMN reservation JSONB NOT NULL DEFAULT '{}'")
    op.execute("CREATE INDEX ix_assistant_runs_created_at ON assistant_runs(created_at)")
    op.execute("""CREATE TABLE assistant_service_policies (
        id VARCHAR(16) PRIMARY KEY, max_running INTEGER NOT NULL, max_queued INTEGER NOT NULL,
        user_requests_per_minute INTEGER NOT NULL, queue_timeout_seconds INTEGER NOT NULL,
        version INTEGER NOT NULL)""")
    # Old paid snapshots retain their advertised limits, with an explicit additive attachment allowance.
    op.execute("""UPDATE membership_plans SET limits=limits || '{"assistant_storage_bytes": 104857600}'::jsonb
        WHERE NOT (limits ? 'assistant_storage_bytes')""")
    op.execute("""UPDATE membership_grants SET snapshot=jsonb_set(snapshot, '{limits}',
        (snapshot->'limits') || '{"assistant_storage_bytes": 104857600}'::jsonb)
        WHERE NOT (snapshot->'limits' ? 'assistant_storage_bytes')""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM vault.assistant_connections WHERE kind='mcp')")):
        raise RuntimeError("Downgrading would remove MCP isolation; use a reviewed checkpoint restore")
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM assistant_runs WHERE capability_report <> '{}'::jsonb)")):
        raise RuntimeError("Retire capability test records before downgrade")
    op.drop_table("assistant_service_policies")
    op.drop_index("ix_assistant_runs_created_at", table_name="assistant_runs")
    op.drop_column("assistant_usage", "reservation")
    for column in ("capability_report", "queued_at", "started_at", "first_event_at", "error_code"):
        op.drop_column("assistant_runs", column)
    op.drop_column("assistant_connections", "visibility", schema="vault")
    op.drop_column("assistant_connections", "owner_id", schema="vault")
