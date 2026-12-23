"""Refer to scheduled tasks by uuid in events

Revision ID: e7b2d4a9c136
Revises: c1f8a5d3e902
Create Date: 2026-12-23 00:00:01.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7b2d4a9c136"
down_revision: str | Sequence[str] | None = "c1f8a5d3e902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_event = sqlalchemy.table(
    "event", sqlalchemy.column("type"), sqlalchemy.column("subject_id")
)
_scheduled_task = sqlalchemy.table(
    "scheduled_task", sqlalchemy.column("dbid"), sqlalchemy.column("uuid")
)


def upgrade() -> None:
    """Upgrade schema."""
    connection = op.get_bind()
    is_task_event = _event.c.type.startswith("scheduled_task_")

    task_uuids = {
        str(dbid): task_uuid
        for dbid, task_uuid in connection.execute(
            sqlalchemy.select(_scheduled_task.c.dbid, _scheduled_task.c.uuid)
        )
    }

    for subject_id in connection.scalars(
        sqlalchemy.select(_event.c.subject_id).where(is_task_event).distinct()
    ).all():
        # Events of a task which does not exist anymore get a random
        # uuid, which still ties them together.
        connection.execute(
            _event.update()
            .where(is_task_event, _event.c.subject_id == subject_id)
            .values(subject_id=task_uuids.get(subject_id) or str(uuid.uuid4()))
        )


def downgrade() -> None:
    """Downgrade schema."""
    connection = op.get_bind()

    for dbid, task_uuid in connection.execute(
        sqlalchemy.select(_scheduled_task.c.dbid, _scheduled_task.c.uuid)
    ).all():
        connection.execute(
            _event.update()
            .where(_event.c.subject_id == task_uuid)
            .values(subject_id=str(dbid))
        )
