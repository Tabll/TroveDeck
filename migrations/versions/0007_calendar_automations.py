"""calendar_automations

Revision: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "calendar_schedules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("definition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("action_kind", sa.String(length=24), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("pause_reason", sa.String(length=160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_calendar_schedules_next_run_at"), "calendar_schedules", ["next_run_at"], unique=False
    )
    op.create_index(op.f("ix_calendar_schedules_owner_id"), "calendar_schedules", ["owner_id"], unique=False)
    op.create_table(
        "schedule_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("schedule_id", sa.String(length=36), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["schedule_id"],
            ["calendar_schedules.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("schedule_id", "scheduled_at"),
    )
    op.create_index(op.f("ix_schedule_runs_schedule_id"), "schedule_runs", ["schedule_id"], unique=False)
    op.create_table(
        "contribution_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("book_id", sa.String(length=36), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("employee_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("employer_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("employee_credit", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("employer_credit", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("reversed", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["schedule_runs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index(
        op.f("ix_contribution_records_book_id"), "contribution_records", ["book_id"], unique=False
    )
    op.create_index(
        op.f("ix_contribution_records_business_date"), "contribution_records", ["business_date"], unique=False
    )
    op.add_column("transactions", sa.Column("automation_run_id", sa.String(length=36), nullable=True))
    op.create_index(
        op.f("ix_transactions_automation_run_id"), "transactions", ["automation_run_id"], unique=False
    )
    op.create_foreign_key(
        "transactions_automation_run_id_fkey", "transactions", "schedule_runs", ["automation_run_id"], ["id"]
    )


def downgrade():
    op.drop_constraint("transactions_automation_run_id_fkey", "transactions", type_="foreignkey")
    op.drop_index(op.f("ix_transactions_automation_run_id"), table_name="transactions")
    op.drop_column("transactions", "automation_run_id")
    op.drop_index(op.f("ix_contribution_records_business_date"), table_name="contribution_records")
    op.drop_index(op.f("ix_contribution_records_book_id"), table_name="contribution_records")
    op.drop_table("contribution_records")
    op.drop_index(op.f("ix_schedule_runs_schedule_id"), table_name="schedule_runs")
    op.drop_table("schedule_runs")
    op.drop_index(op.f("ix_calendar_schedules_owner_id"), table_name="calendar_schedules")
    op.drop_index(op.f("ix_calendar_schedules_next_run_at"), table_name="calendar_schedules")
    op.drop_table("calendar_schedules")
