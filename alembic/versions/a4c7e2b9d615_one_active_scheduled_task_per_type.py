"""Allow only one pending or running scheduled task per type

Extra pending tasks which already exist are cancelled. A running task
is kept over a pending one, and otherwise the oldest task is kept.

Revision ID: a4c7e2b9d615
Revises: 5d2e9f7a1b83
Create Date: 2026-12-23 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4c7e2b9d615"
down_revision: str | Sequence[str] | None = "5d2e9f7a1b83"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        """
        UPDATE scheduled_task
        SET state = 'cancelled',
            state_changed_at = CURRENT_TIMESTAMP,
            finished_at = CURRENT_TIMESTAMP
        WHERE state IN ('pending', 'running')
        AND dbid != (
            SELECT kept.dbid FROM scheduled_task AS kept
            WHERE kept.task_type = scheduled_task.task_type
            AND kept.state IN ('pending', 'running')
            ORDER BY kept.state = 'running' DESC, kept.dbid
            LIMIT 1
        )
        """
    )
    op.create_index(
        "ix_scheduled_task_one_active_per_type",
        "scheduled_task",
        ["task_type"],
        unique=True,
        sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Cancelled tasks are not restored.
    op.drop_index("ix_scheduled_task_one_active_per_type", "scheduled_task")
