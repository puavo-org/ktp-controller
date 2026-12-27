"""Rename background tasks to background jobs

Revision ID: b1f4d7c9e053
Revises: a8c3e1f6b492
Create Date: 2026-12-27 00:00:01.000000

"""

from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1f4d7c9e053"
down_revision: str | Sequence[str] | None = "a8c3e1f6b492"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_event = sqlalchemy.table(
    "event",
    sqlalchemy.column("dbid"),
    sqlalchemy.column("type"),
    sqlalchemy.column("data", sqlalchemy.JSON),
)


def _indexed_columns(noun: str) -> tuple[str, ...]:
    return ("dbrow_created_at", f"{noun}_type", "not_before", "state", "uuid")


def _rename(old: str, new: str) -> None:
    old_table, new_table = f"background_{old}", f"background_{new}"

    # Indexes keep their names when a table is renamed, so they are
    # created again.
    for column in _indexed_columns(old):
        op.drop_index(f"ix_{old_table}_{column}", old_table)
    op.drop_index(f"ix_{old_table}_one_active_per_type", old_table)

    op.rename_table(old_table, new_table)
    op.execute(f"ALTER TABLE {new_table} RENAME COLUMN {old}_type TO {new}_type")

    for column in _indexed_columns(new):
        op.create_index(
            f"ix_{new_table}_{column}", new_table, [column], unique=column == "uuid"
        )
    op.create_index(
        f"ix_{new_table}_one_active_per_type",
        new_table,
        [f"{new}_type"],
        unique=True,
        sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
    )

    # Events: their types are named after the table, and their data
    # refers to it.
    connection = op.get_bind()
    renamed_keys = {f"{old}_uuid": f"{new}_uuid", f"{old}_type": f"{new}_type"}
    for dbid, event_type, data in connection.execute(
        sqlalchemy.select(_event.c.dbid, _event.c.type, _event.c.data).where(
            _event.c.type.startswith(f"{old_table}_", autoescape=True)
        )
    ).all():
        connection.execute(
            _event.update()
            .where(_event.c.dbid == dbid)
            .values(
                type=new_table + event_type.removeprefix(old_table),
                data={renamed_keys.get(k, k): v for k, v in data.items()},
            )
        )


def upgrade() -> None:
    """Upgrade schema."""
    _rename("task", "job")


def downgrade() -> None:
    """Downgrade schema."""
    _rename("job", "task")
