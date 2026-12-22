"""Encrypted self-service recovery handoff, without changing existing vaults."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    from knowledgecenter.models import RecoveryDelivery
    RecoveryDelivery.__table__.create(op.get_bind())


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM vault.recovery_deliveries)")):
        raise RuntimeError("Recovery handoff requires a reviewed checkpoint restore, not a destructive downgrade")
    op.drop_table("recovery_deliveries", schema="vault")
