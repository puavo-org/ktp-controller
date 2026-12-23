"""Replace task payload and trigger with args and conditions

Revision ID: d5e1b8c4a729
Revises: b9d4f7a2c851
Create Date: 2026-12-23 00:00:04.000000

"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5e1b8c4a729"
down_revision: str | Sequence[str] | None = "b9d4f7a2c851"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_task = sqlalchemy.table(
    "scheduled_task",
    sqlalchemy.column("dbid"),
    sqlalchemy.column("task_type"),
    sqlalchemy.column("payload", sqlalchemy.JSON),
    sqlalchemy.column("trigger_kind"),
    sqlalchemy.column("trigger", sqlalchemy.JSON),
    sqlalchemy.column("args", sqlalchemy.JSON),
    sqlalchemy.column("conditions", sqlalchemy.JSON),
    sqlalchemy.column("requires_idle", sqlalchemy.Boolean),
)
_event = sqlalchemy.table(
    "event",
    sqlalchemy.column("dbid"),
    sqlalchemy.column("type"),
    sqlalchemy.column("data", sqlalchemy.JSON),
)

_OLD_COLUMNS = ("payload", "trigger_kind", "trigger")
_NEW_COLUMNS = ("args", "conditions", "requires_idle")


def _without(mapping: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in mapping.items() if k != key}


def _to_when(trigger: dict[str, Any]) -> list[Any]:
    when: list[Any] = [{"idle": True}]
    if trigger.get("not_before") is not None:
        when += ["AND", {"not_before": trigger["not_before"]}]
    return when


def _to_trigger(when: list[Any]) -> dict[str, Any]:
    # The old format cannot express a task which does not require idle.
    not_before = next(
        (c["not_before"] for c in when if isinstance(c, dict) and "not_before" in c),
        None,
    )
    return {"kind": "when_idle", "not_before": not_before}


def _rebuild_scheduled_task(drop: Sequence[str], require: Sequence[str]) -> None:
    # Rebuilding a table does not preserve the WHERE clause of an index.
    op.drop_index("ix_scheduled_task_one_active_per_type", "scheduled_task")
    with op.batch_alter_table(
        "scheduled_task", table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        for name in require:
            batch_op.alter_column(name, nullable=False)
        for name in drop:
            batch_op.drop_column(name)
    op.create_index(
        "ix_scheduled_task_one_active_per_type",
        "scheduled_task",
        ["task_type"],
        unique=True,
        sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
    )


def _update_events(convert: Any) -> None:
    connection = op.get_bind()
    for dbid, data in connection.execute(
        sqlalchemy.select(_event.c.dbid, _event.c.data).where(
            _event.c.type == "scheduled_task_created"
        )
    ).all():
        connection.execute(
            _event.update().where(_event.c.dbid == dbid).values(data=convert(data))
        )


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("scheduled_task", sqlalchemy.Column("args", sqlalchemy.JSON()))
    op.add_column("scheduled_task", sqlalchemy.Column("conditions", sqlalchemy.JSON()))
    op.add_column(
        "scheduled_task", sqlalchemy.Column("requires_idle", sqlalchemy.Boolean())
    )

    connection = op.get_bind()
    for dbid, payload, trigger in connection.execute(
        sqlalchemy.select(_task.c.dbid, _task.c.payload, _task.c.trigger)
    ).all():
        connection.execute(
            _task.update()
            .where(_task.c.dbid == dbid)
            .values(
                args=_without(payload, "type"),
                conditions=_to_when(trigger),
                requires_idle=True,
            )
        )

    _update_events(
        lambda data: {
            "task_uuid": data["task_uuid"],
            "task_type": data["task_type"],
            "args": _without(data["payload"], "type"),
            "when": _to_when(data["trigger"]),
        }
    )

    op.drop_index("ix_scheduled_task_trigger_kind", "scheduled_task")
    _rebuild_scheduled_task(drop=_OLD_COLUMNS, require=_NEW_COLUMNS)


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column("scheduled_task", sqlalchemy.Column("payload", sqlalchemy.JSON()))
    op.add_column(
        "scheduled_task", sqlalchemy.Column("trigger_kind", sqlalchemy.String())
    )
    op.add_column("scheduled_task", sqlalchemy.Column("trigger", sqlalchemy.JSON()))

    connection = op.get_bind()
    for dbid, task_type, args, when in connection.execute(
        sqlalchemy.select(
            _task.c.dbid, _task.c.task_type, _task.c.args, _task.c.conditions
        )
    ).all():
        connection.execute(
            _task.update()
            .where(_task.c.dbid == dbid)
            .values(
                payload={"type": task_type, **args},
                trigger_kind="when_idle",
                trigger=_to_trigger(when),
            )
        )

    _update_events(
        lambda data: {
            "task_uuid": data["task_uuid"],
            "task_type": data["task_type"],
            "payload": {"type": data["task_type"], **data["args"]},
            "trigger": _to_trigger(data["when"]),
        }
    )

    _rebuild_scheduled_task(drop=_NEW_COLUMNS, require=_OLD_COLUMNS)
    op.create_index(
        "ix_scheduled_task_trigger_kind", "scheduled_task", ["trigger_kind"]
    )
