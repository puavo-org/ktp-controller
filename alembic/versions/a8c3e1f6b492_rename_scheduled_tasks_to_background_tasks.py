"""Rename scheduled tasks to background tasks

Revision ID: a8c3e1f6b492
Revises: d5e1b8c4a729
Create Date: 2026-12-27 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8c3e1f6b492"
down_revision: str | Sequence[str] | None = "d5e1b8c4a729"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_INDEXED_COLUMNS = ("dbrow_created_at", "task_type", "not_before", "state", "uuid")


def _rename(old: str, new: str) -> None:
    # Indexes keep their names when a table is renamed, so they are
    # created again.
    for column in _INDEXED_COLUMNS:
        op.drop_index(f"ix_{old}_{column}", old)
    op.drop_index(f"ix_{old}_one_active_per_type", old)

    op.rename_table(old, new)

    for column in _INDEXED_COLUMNS:
        op.create_index(f"ix_{new}_{column}", new, [column], unique=column == "uuid")
    op.create_index(
        f"ix_{new}_one_active_per_type",
        new,
        ["task_type"],
        unique=True,
        sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
    )

    # Event types are named after the tasks.
    op.execute(
        f"UPDATE event SET type = replace(type, '{old}_', '{new}_') "
        f"WHERE substr(type, 1, {len(old) + 1}) = '{old}_'"
    )


def upgrade() -> None:
    """Upgrade schema."""
    _rename("scheduled_task", "background_task")


def downgrade() -> None:
    """Downgrade schema."""
    _rename("background_task", "scheduled_task")
