"""Membership plans, account controls and durable usage accounting."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade():
    from knowledgecenter.models import (
        CommercialSettings,
        DocumentContentUsage,
        MembershipEvent,
        MembershipGrant,
        MembershipPlan,
        TokenCharge,
    )

    op.add_column("users", sa.Column("disabled_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("membership_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("users", sa.Column("legacy_access", sa.Boolean(), nullable=False, server_default="true"))
    op.alter_column("users", "legacy_access", server_default="false")
    for model in (MembershipPlan, MembershipGrant, MembershipEvent, CommercialSettings, TokenCharge, DocumentContentUsage):
        model.__table__.create(op.get_bind())
    op.execute("""INSERT INTO document_content_usage (document_id, content_hash, byte_size, created_at)
        SELECT id, content_hash, byte_size, now() FROM documents WHERE content_hash IS NOT NULL
        ON CONFLICT DO NOTHING""")
    op.execute("""INSERT INTO document_content_usage (document_id, content_hash, created_at)
        SELECT DISTINCT document_id, content_hash, now() FROM revisions WHERE content_hash IS NOT NULL
        ON CONFLICT DO NOTHING""")


def downgrade():
    connection = op.get_bind()
    for name in ("membership_grants", "membership_events", "token_charges", "document_content_usage"):
        if connection.execute(sa.text("SELECT EXISTS (SELECT 1 FROM " + name + ")")).scalar():
            raise RuntimeError("Membership accounting requires a reviewed checkpoint restore, not a destructive downgrade")
    if connection.execute(sa.text("SELECT EXISTS (SELECT 1 FROM membership_plans WHERE kind != 'free' OR version > 1) OR EXISTS (SELECT 1 FROM commercial_settings WHERE version > 1)")).scalar():
        raise RuntimeError("Configured commercial settings require checkpoint restore")
    if connection.execute(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE disabled_at IS NOT NULL OR legacy_access = false)")).scalar():
        raise RuntimeError("Account controls cannot be removed while non-legacy accounts exist")
    for name in ("document_content_usage", "token_charges", "commercial_settings", "membership_events", "membership_grants", "membership_plans"):
        op.drop_table(name)
    for name in ("legacy_access", "membership_version", "last_login_at", "disabled_at"):
        op.drop_column("users", name)
