"""Move the subject of an event into its data

The subject_id column is replaced with "command_uuid" or "task_uuid" in
the data of the event.

Revision ID: b9d4f7a2c851
Revises: f3a9c6b1d274
Create Date: 2026-12-23 00:00:03.000000

"""

from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9d4f7a2c851"
down_revision: str | Sequence[str] | None = "f3a9c6b1d274"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_event = sqlalchemy.table(
    "event",
    sqlalchemy.column("dbid"),
    sqlalchemy.column("type"),
    sqlalchemy.column("subject_id"),
    sqlalchemy.column("data", sqlalchemy.JSON),
)


def _data_key(event_type: str) -> str:
    return "task_uuid" if event_type.startswith("scheduled_task_") else "command_uuid"


def upgrade() -> None:
    """Upgrade schema."""
    connection = op.get_bind()

    for dbid, event_type, subject_id, data in connection.execute(
        sqlalchemy.select(
            _event.c.dbid, _event.c.type, _event.c.subject_id, _event.c.data
        )
    ).all():
        connection.execute(
            _event.update()
            .where(_event.c.dbid == dbid)
            .values(data={_data_key(event_type): subject_id, **data})
        )

    op.drop_index("ix_event_subject_id", "event")
    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("subject_id")


def downgrade() -> None:
    """Downgrade schema."""
    connection = op.get_bind()

    op.add_column("event", sqlalchemy.Column("subject_id", sqlalchemy.String()))

    for dbid, event_type, data in connection.execute(
        sqlalchemy.select(_event.c.dbid, _event.c.type, _event.c.data)
    ).all():
        subject_id = data.pop(_data_key(event_type), "")
        connection.execute(
            _event.update()
            .where(_event.c.dbid == dbid)
            .values(subject_id=subject_id, data=data)
        )

    with op.batch_alter_table("event") as batch_op:
        batch_op.alter_column("subject_id", nullable=False)
    op.create_index("ix_event_subject_id", "event", ["subject_id"])
