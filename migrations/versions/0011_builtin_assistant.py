"""Builtin assistant, encrypted connections, durable approvals and usage.

Revision: 0011. Frozen SQL generated from the reviewed initial assistant schema.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE vault.assistant_connections (
        id VARCHAR(36) NOT NULL,
        kind VARCHAR(16) NOT NULL,
        name VARCHAR(100) NOT NULL,
        protocol VARCHAR(32) NOT NULL,
        endpoint VARCHAR(2000) NOT NULL,
        enabled BOOLEAN NOT NULL,
        version INTEGER NOT NULL,
        config JSONB NOT NULL,
        vault_id VARCHAR(36) NOT NULL,
        key_id VARCHAR(36) NOT NULL,
        nonce BYTEA NOT NULL,
        ciphertext BYTEA NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(vault_id) REFERENCES vault.vaults (id)
        )
    """)
    op.execute("""
        CREATE TABLE assistant_conversations (
        id VARCHAR(36) NOT NULL,
        owner_id VARCHAR(36) NOT NULL,
        title VARCHAR(100) NOT NULL,
        archived BOOLEAN NOT NULL,
        version INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(owner_id) REFERENCES users (id)
        )
    """)
    op.execute("CREATE INDEX ix_assistant_conversations_owner_id ON assistant_conversations (owner_id)")
    op.execute("CREATE INDEX ix_assistant_conversations_updated_at ON assistant_conversations (updated_at)")
    op.execute("""
        CREATE TABLE assistant_runs (
        id VARCHAR(36) NOT NULL,
        owner_id VARCHAR(36) NOT NULL,
        conversation_id VARCHAR(36) NOT NULL,
        request_key VARCHAR(128) NOT NULL,
        request_hash VARCHAR(64) NOT NULL,
        prompt TEXT NOT NULL,
        connection_id VARCHAR(36) NOT NULL,
        connection_version INTEGER NOT NULL,
        model JSONB NOT NULL,
        reasoning VARCHAR(24) NOT NULL,
        modules JSONB NOT NULL,
        external_ids JSONB NOT NULL,
        state VARCHAR(32) NOT NULL,
        generation INTEGER NOT NULL,
        session_hash VARCHAR(64) NOT NULL,
        cancel_requested BOOLEAN NOT NULL,
        context JSONB NOT NULL,
        blocks JSONB NOT NULL,
        event_seq INTEGER NOT NULL,
        round_count INTEGER NOT NULL,
        error VARCHAR(500),
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        heartbeat_at TIMESTAMP WITH TIME ZONE NOT NULL,
        finished_at TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        UNIQUE (owner_id, request_key),
        FOREIGN KEY(owner_id) REFERENCES users (id),
        FOREIGN KEY(conversation_id) REFERENCES assistant_conversations (id)
        )
    """)
    op.execute("CREATE INDEX ix_assistant_runs_conversation_id ON assistant_runs (conversation_id)")
    op.execute("CREATE INDEX ix_assistant_runs_owner_id ON assistant_runs (owner_id)")
    op.execute("CREATE INDEX ix_assistant_runs_state ON assistant_runs (state)")
    op.execute("""
        CREATE TABLE assistant_events (
        run_id VARCHAR(36) NOT NULL,
        seq INTEGER NOT NULL,
        kind VARCHAR(40) NOT NULL,
        payload JSONB NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        PRIMARY KEY (run_id, seq),
        FOREIGN KEY(run_id) REFERENCES assistant_runs (id)
        )
    """)
    op.execute("""
        CREATE TABLE assistant_tool_calls (
        id VARCHAR(36) NOT NULL,
        run_id VARCHAR(36) NOT NULL,
        ordinal INTEGER NOT NULL,
        provider_id VARCHAR(200) NOT NULL,
        name VARCHAR(200) NOT NULL,
        source VARCHAR(36) NOT NULL,
        connection_version INTEGER,
        schema_hash VARCHAR(64) NOT NULL,
        arguments JSONB NOT NULL,
        fingerprint VARCHAR(64) NOT NULL,
        preview JSONB NOT NULL,
        state VARCHAR(24) NOT NULL,
        result JSONB,
        approval_expires_at TIMESTAMP WITH TIME ZONE,
        decided_by VARCHAR(80),
        decided_at TIMESTAMP WITH TIME ZONE,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (run_id, ordinal),
        FOREIGN KEY(run_id) REFERENCES assistant_runs (id)
        )
    """)
    op.execute("CREATE INDEX ix_assistant_tool_calls_run_id ON assistant_tool_calls (run_id)")
    op.execute("""
        CREATE TABLE assistant_usage (
        id VARCHAR(36) NOT NULL,
        run_id VARCHAR(36) NOT NULL,
        owner_id VARCHAR(36) NOT NULL,
        connection_id VARCHAR(36) NOT NULL,
        model VARCHAR(200) NOT NULL,
        protocol VARCHAR(32) NOT NULL,
        round INTEGER NOT NULL,
        provider_request_id VARCHAR(200),
        input_tokens BIGINT,
        output_tokens BIGINT,
        cache_read_tokens BIGINT,
        cache_write_tokens BIGINT,
        uncached_input_tokens BIGINT,
        reasoning_tokens BIGINT,
        total_tokens BIGINT,
        raw_usage JSONB NOT NULL,
        complete BOOLEAN NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        finished_at TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        UNIQUE (run_id, round),
        FOREIGN KEY(run_id) REFERENCES assistant_runs (id),
        FOREIGN KEY(owner_id) REFERENCES users (id)
        )
    """)
    op.execute("CREATE INDEX ix_assistant_usage_connection_id ON assistant_usage (connection_id)")
    op.execute("CREATE INDEX ix_assistant_usage_created_at ON assistant_usage (created_at)")
    op.execute("CREATE INDEX ix_assistant_usage_owner_id ON assistant_usage (owner_id)")
    op.execute("CREATE INDEX ix_assistant_usage_run_id ON assistant_usage (run_id)")


def downgrade():
    tables = [
        "assistant_usage",
        "assistant_tool_calls",
        "assistant_events",
        "assistant_runs",
        "assistant_conversations",
        "vault.assistant_connections",
    ]
    for table in tables:
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError("Assistant data requires a reviewed retirement before downgrade")
    for table in tables:
        op.execute(f"DROP TABLE {table}")
