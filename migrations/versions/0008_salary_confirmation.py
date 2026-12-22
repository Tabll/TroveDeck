"""Replace unused standalone contributions with confirmed salary allocations.

Revision: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    # The owner explicitly requested a clean replacement, without historical conversion.
    # Refuse an unexpected populated installation rather than silently deleting money records.
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM contribution_records")) or conn.scalar(
        sa.text("SELECT count(*) FROM calendar_schedules WHERE action_kind = 'contribution'")
    ):
        raise RuntimeError("Standalone contributions must be empty before replacing this unused model")
    op.drop_table("contribution_records")
    op.add_column("accounts", sa.Column("benefit_kind", sa.String(24), nullable=True))
    op.create_table(
        "salaries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("schedule_runs.id"), unique=True, nullable=True),
        sa.Column("book_id", sa.String(36), sa.ForeignKey("books.id"), nullable=False, index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("pay_date", sa.Date(), nullable=False, index=True),
        sa.Column("config", postgresql.JSONB(), nullable=False),
        sa.Column("totals", postgresql.JSONB(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("net_amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("credited_amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_date", sa.Date(), nullable=True),
        sa.Column("change_reason", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('pending','confirmed','canceled','reversed')", name="salary_state"),
    )
    op.create_table(
        "salary_contributions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("salary_id", sa.String(36), sa.ForeignKey("salaries.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        *(
            sa.Column(name, sa.Numeric(24, 8), nullable=False)
            for name in (
                "employee_amount",
                "employer_amount",
                "employee_credit",
                "employer_credit",
            )
        ),
        sa.UniqueConstraint("salary_id", "kind"),
    )
    op.add_column("transactions", sa.Column("salary_id", sa.String(36), nullable=True))
    op.create_foreign_key("transactions_salary_id_fkey", "transactions", "salaries", ["salary_id"], ["id"])
    op.create_index("ix_transactions_salary_id", "transactions", ["salary_id"])


def downgrade():
    raise RuntimeError("Salary allocations cannot be downgraded; restore a verified checkpoint")
