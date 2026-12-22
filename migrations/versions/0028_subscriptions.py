"""Immutable billing snapshots, sandbox event inbox and verified account recovery.

Revision ID: 0028
Revises: 0027
"""

from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

def upgrade():

    op.execute('\nCREATE TABLE billing_events (\n\tid VARCHAR(36) NOT NULL, \n\tprovider VARCHAR(16) NOT NULL, \n\tenvironment VARCHAR(16) NOT NULL, \n\texternal_id VARCHAR(200) NOT NULL, \n\tkind VARCHAR(100) NOT NULL, \n\tfacts JSONB NOT NULL, \n\tstate VARCHAR(24) NOT NULL, \n\tattempts INTEGER NOT NULL, \n\terror_code VARCHAR(80), \n\tnext_attempt_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tfinished_at TIMESTAMP WITH TIME ZONE, \n\tPRIMARY KEY (id), \n\tUNIQUE (provider, environment, external_id)\n)\n\n')

    op.execute('CREATE INDEX ix_billing_events_next_attempt_at ON billing_events (next_attempt_at)')

    op.execute('\nCREATE TABLE public_rate_limits (\n\tkey VARCHAR(64) NOT NULL, \n\twindow_start TIMESTAMP WITH TIME ZONE NOT NULL, \n\tcount INTEGER NOT NULL, \n\tPRIMARY KEY (key)\n)\n\n')

    op.execute('\nCREATE TABLE account_challenges (\n\tid VARCHAR(64) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\tpurpose VARCHAR(16) NOT NULL, \n\temail VARCHAR(254) NOT NULL, \n\tpassword_fingerprint VARCHAR(64) NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tused_at TIMESTAMP WITH TIME ZONE, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id)\n)\n\n')

    op.execute('CREATE INDEX ix_account_challenges_owner_id ON account_challenges (owner_id)')

    op.execute('\nCREATE TABLE account_contacts (\n\towner_id VARCHAR(36) NOT NULL, \n\temail VARCHAR(254), \n\tverified_at TIMESTAMP WITH TIME ZONE, \n\tversion INTEGER NOT NULL, \n\tPRIMARY KEY (owner_id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tUNIQUE (email)\n)\n\n')

    op.execute('\nCREATE TABLE billing_accounts (\n\towner_id VARCHAR(36) NOT NULL, \n\tapple_token VARCHAR(36) NOT NULL, \n\tsandbox_enabled BOOLEAN NOT NULL, \n\tversion INTEGER NOT NULL, \n\tPRIMARY KEY (owner_id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tUNIQUE (apple_token)\n)\n\n')

    op.execute("\nCREATE TABLE billing_products (\n\tid VARCHAR(36) NOT NULL, \n\tprovider VARCHAR(16) NOT NULL, \n\tenvironment VARCHAR(16) NOT NULL, \n\texternal_id VARCHAR(200) NOT NULL, \n\tplan_id VARCHAR(36) NOT NULL, \n\tname VARCHAR(100) NOT NULL, \n\tsnapshot JSONB NOT NULL, \n\tamount NUMERIC(18, 4) NOT NULL, \n\tcurrency VARCHAR(3) NOT NULL, \n\tmonths INTEGER NOT NULL, \n\tquota_mode VARCHAR(16) NOT NULL, \n\tenabled BOOLEAN NOT NULL, \n\tversion INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (provider, environment, external_id), \n\tCHECK (provider IN ('apple','paddle') AND environment = 'sandbox'), \n\tCHECK (amount >= 0 AND months IN (1,12)), \n\tFOREIGN KEY(plan_id) REFERENCES membership_plans (id)\n)\n\n")

    op.execute('\nCREATE TABLE billing_orders (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\trequest_key VARCHAR(128) NOT NULL, \n\tprovider VARCHAR(16) NOT NULL, \n\tenvironment VARCHAR(16) NOT NULL, \n\tproduct_id VARCHAR(36) NOT NULL, \n\tsnapshot JSONB NOT NULL, \n\texternal_id VARCHAR(200), \n\tstate VARCHAR(24) NOT NULL, \n\terror_code VARCHAR(80), \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (owner_id, request_key), \n\tUNIQUE (provider, environment, external_id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tFOREIGN KEY(product_id) REFERENCES billing_products (id)\n)\n\n')

    op.execute('CREATE INDEX ix_billing_orders_owner_id ON billing_orders (owner_id)')

    op.execute('\nCREATE TABLE billing_subscriptions (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\tprovider VARCHAR(16) NOT NULL, \n\tenvironment VARCHAR(16) NOT NULL, \n\texternal_id VARCHAR(200) NOT NULL, \n\tproduct_id VARCHAR(36) NOT NULL, \n\tsnapshot JSONB NOT NULL, \n\tstatus VARCHAR(32) NOT NULL, \n\tauto_renew BOOLEAN, \n\tperiod_start TIMESTAMP WITH TIME ZONE NOT NULL, \n\tquota_anchor TIMESTAMP WITH TIME ZONE NOT NULL, \n\tperiod_end TIMESTAMP WITH TIME ZONE NOT NULL, \n\tgrace_end TIMESTAMP WITH TIME ZONE, \n\tobserved_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\treconciled_at TIMESTAMP WITH TIME ZONE, \n\tnext_check_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tlast_error VARCHAR(80), \n\tversion INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (provider, environment, external_id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tFOREIGN KEY(product_id) REFERENCES billing_products (id)\n)\n\n')

    op.execute('CREATE INDEX ix_billing_subscriptions_next_check_at ON billing_subscriptions (next_check_at)')

    op.execute('CREATE INDEX ix_billing_subscriptions_owner_id ON billing_subscriptions (owner_id)')

    op.execute('\nCREATE TABLE mail_deliveries (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\tchallenge_id VARCHAR(64), \n\tpayload BYTEA, \n\tstate VARCHAR(24) NOT NULL, \n\terror_code VARCHAR(80), \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tsent_at TIMESTAMP WITH TIME ZONE, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tFOREIGN KEY(challenge_id) REFERENCES account_challenges (id)\n)\n\n')

    op.execute('CREATE INDEX ix_mail_deliveries_owner_id ON mail_deliveries (owner_id)')

    op.execute('\nCREATE TABLE vault.service_integrations (\n\tid VARCHAR(24) NOT NULL, \n\tvault_id VARCHAR(36) NOT NULL, \n\tenabled BOOLEAN NOT NULL, \n\tconfig JSONB NOT NULL, \n\tkey_id VARCHAR(36) NOT NULL, \n\tnonce BYTEA NOT NULL, \n\tciphertext BYTEA NOT NULL, \n\tversion INTEGER NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(vault_id) REFERENCES vault.vaults (id)\n)\n\n')

    op.execute('\nCREATE TABLE billing_quota_periods (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\tsubscription_id VARCHAR(36) NOT NULL, \n\tstarts_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tends_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tsnapshot JSONB NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (subscription_id, starts_at), \n\tCHECK (ends_at > starts_at), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tFOREIGN KEY(subscription_id) REFERENCES billing_subscriptions (id)\n)\n\n')

    op.execute('CREATE INDEX ix_billing_quota_periods_owner_id ON billing_quota_periods (owner_id)')

    op.execute('\nCREATE TABLE billing_transactions (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(36) NOT NULL, \n\tsubscription_id VARCHAR(36) NOT NULL, \n\tprovider VARCHAR(16) NOT NULL, \n\tenvironment VARCHAR(16) NOT NULL, \n\texternal_id VARCHAR(200) NOT NULL, \n\tproduct_id VARCHAR(36) NOT NULL, \n\tamount NUMERIC(18, 4) NOT NULL, \n\tcurrency VARCHAR(3) NOT NULL, \n\trefunded_amount NUMERIC(18, 4) NOT NULL, \n\tstate VARCHAR(24) NOT NULL, \n\tperiod_start TIMESTAMP WITH TIME ZONE NOT NULL, \n\tperiod_end TIMESTAMP WITH TIME ZONE NOT NULL, \n\tobserved_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (provider, environment, external_id), \n\tCHECK (amount >= 0 AND refunded_amount >= 0 AND refunded_amount <= amount), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tFOREIGN KEY(subscription_id) REFERENCES billing_subscriptions (id), \n\tFOREIGN KEY(product_id) REFERENCES billing_products (id)\n)\n\n')

    op.execute('CREATE INDEX ix_billing_transactions_owner_id ON billing_transactions (owner_id)')

    op.execute("ALTER TABLE token_charges ADD COLUMN IF NOT EXISTS quota_period_id VARCHAR(36)")

    op.execute("ALTER TABLE web_tool_charges ADD COLUMN IF NOT EXISTS quota_period_id VARCHAR(36)")

    op.execute("ALTER TABLE speech_charges ADD COLUMN IF NOT EXISTS quota_period_id VARCHAR(36)")

def downgrade():
    tables = ["mail_deliveries", "account_challenges", "account_contacts", "billing_quota_periods", "billing_transactions", "billing_orders", "billing_subscriptions", "billing_products", "billing_events", "billing_accounts", "public_rate_limits", "vault.service_integrations"]
    for name in tables:
        if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM " + name + ")")):
            raise RuntimeError("Billing rollback requires a reviewed encrypted checkpoint; never discard payment or recovery records.")
    for name in tables:
        op.execute("DROP TABLE " + name)
    for name in ("token_charges", "web_tool_charges", "speech_charges"):
        op.drop_column(name, "quota_period_id")
