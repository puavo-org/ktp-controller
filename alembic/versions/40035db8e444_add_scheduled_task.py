"""Add ScheduledTask

Revision ID: 40035db8e444
Revises: 9d55980d2872
Create Date: 2026-12-21 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "40035db8e444"
down_revision: str | Sequence[str] | None = "9d55980d2872"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "scheduled_task",
        sa.Column("dbid", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dbrow_created_at", sa.DateTime(), nullable=False),
        sa.Column("task_type", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("trigger_kind", sa.String(), nullable=False),
        sa.Column("trigger", sa.JSON(), nullable=False),
        sa.Column("not_before", sa.DateTime(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("state_changed_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("dbid"),
    )
    op.create_index(
        op.f("ix_scheduled_task_dbrow_created_at"),
        "scheduled_task",
        ["dbrow_created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_scheduled_task_task_type"),
        "scheduled_task",
        ["task_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_scheduled_task_trigger_kind"),
        "scheduled_task",
        ["trigger_kind"],
        unique=False,
    )
    op.create_index(
        op.f("ix_scheduled_task_not_before"),
        "scheduled_task",
        ["not_before"],
        unique=False,
    )
    op.create_index(
        op.f("ix_scheduled_task_state"), "scheduled_task", ["state"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_scheduled_task_state"), table_name="scheduled_task")
    op.drop_index(op.f("ix_scheduled_task_not_before"), table_name="scheduled_task")
    op.drop_index(op.f("ix_scheduled_task_trigger_kind"), table_name="scheduled_task")
    op.drop_index(op.f("ix_scheduled_task_task_type"), table_name="scheduled_task")
    op.drop_index(
        op.f("ix_scheduled_task_dbrow_created_at"), table_name="scheduled_task"
    )
    op.drop_table("scheduled_task")
