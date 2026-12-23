"""Add uuid to scheduled tasks and events

Revision ID: c1f8a5d3e902
Revises: a4c7e2b9d615
Create Date: 2026-12-23 00:00:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1f8a5d3e902"
down_revision: str | Sequence[str] | None = "a4c7e2b9d615"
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


def _table_kwargs(table_name: str) -> dict[str, bool]:
    return {"sqlite_autoincrement": True} if table_name == "scheduled_task" else {}


def upgrade() -> None:
    """Upgrade schema."""
    # Rebuilding a table does not preserve the WHERE clause of an index.
    _drop_partial_index()

    for table_name in ("scheduled_task", "event"):
        op.add_column(table_name, sqlalchemy.Column("uuid", sqlalchemy.String()))

        table = sqlalchemy.table(
            table_name, sqlalchemy.column("dbid"), sqlalchemy.column("uuid")
        )
        connection = op.get_bind()
        for dbid in connection.scalars(sqlalchemy.select(table.c.dbid)).all():
            connection.execute(
                table.update()
                .where(table.c.dbid == dbid)
                .values(uuid=str(uuid.uuid4()))
            )

        with op.batch_alter_table(
            table_name, table_kwargs=_table_kwargs(table_name)
        ) as batch_op:
            batch_op.alter_column("uuid", nullable=False)
        op.create_index(f"ix_{table_name}_uuid", table_name, ["uuid"], unique=True)

    _create_partial_index()


def downgrade() -> None:
    """Downgrade schema."""
    _drop_partial_index()

    for table_name in ("scheduled_task", "event"):
        op.drop_index(f"ix_{table_name}_uuid", table_name)
        with op.batch_alter_table(
            table_name, table_kwargs=_table_kwargs(table_name)
        ) as batch_op:
            batch_op.drop_column("uuid")

    _create_partial_index()
