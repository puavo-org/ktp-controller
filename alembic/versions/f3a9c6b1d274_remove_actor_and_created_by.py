"""Remove who sent a command or created a scheduled task

Revision ID: f3a9c6b1d274
Revises: e7b2d4a9c136
Create Date: 2026-12-23 00:00:02.000000

"""

from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3a9c6b1d274"
down_revision: str | Sequence[str] | None = "e7b2d4a9c136"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _drop_partial_index() -> None:
    op.drop_index("ix_scheduled_task_one_active_per_type", "scheduled_task")


def _create_partial_index() -> None:
    op.create_index(
        "ix_scheduled_task_one_active_per_type",
        "scheduled_task",
        ["task_type"],
        unique=True,
        sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
    )


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("actor")

    # Rebuilding a table does not preserve the WHERE clause of an index.
    _drop_partial_index()
    with op.batch_alter_table(
        "scheduled_task", table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.drop_column("created_by")
    _create_partial_index()


def downgrade() -> None:
    """Downgrade schema."""
    # The removed values cannot be restored.
    op.add_column("event", sqlalchemy.Column("actor", sqlalchemy.String()))
    op.add_column(
        "scheduled_task", sqlalchemy.Column("created_by", sqlalchemy.String())
    )
