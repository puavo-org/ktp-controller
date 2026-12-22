# Standard library imports
import datetime
import logging
import typing

# Third-party imports
import fastapi
import fastapi.exceptions
import sqlalchemy
import sqlalchemy.orm

# Internal imports
import ktp_controller.agent.utils
import ktp_controller.events
import ktp_controller.messages
import ktp_controller.scheduled_tasks
import ktp_controller.utils
from ktp_controller.api import models
from ktp_controller.api.database import get_db
from ktp_controller.api.event.log import record_event

# Relative imports
from . import schemas

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "router",
]

router = fastapi.APIRouter(tags=["scheduled_task"])


def _serialize_db_scheduled_task(
    db_task: models.ScheduledTask,
) -> dict[str, typing.Any]:
    return {
        "dbid": db_task.dbid,
        "dbrow_created_at": db_task.dbrow_created_at,
        "task_type": db_task.task_type,
        "payload": db_task.payload,
        "trigger_kind": db_task.trigger_kind,
        "trigger": db_task.trigger,
        "not_before": db_task.not_before,
        "state": db_task.state,
        "state_changed_at": db_task.state_changed_at,
        "started_at": db_task.started_at,
        "finished_at": db_task.finished_at,
        "last_error": db_task.last_error,
        "created_by": db_task.created_by,
    }


def _get_db_scheduled_task_or_404(
    db: sqlalchemy.orm.Session, dbid: int
) -> models.ScheduledTask:
    db_task = db.get(models.ScheduledTask, dbid)
    if db_task is None:
        raise fastapi.exceptions.HTTPException(
            404, detail=f"scheduled task {dbid} not found"
        )
    return db_task


def _record_task_event(
    db: sqlalchemy.orm.Session,
    db_task: models.ScheduledTask,
    event_type: ktp_controller.events.EventType,
    *,
    actor: str | None = None,
    **data: typing.Any,
) -> None:
    record_event(
        db,
        event_type,
        str(db_task.dbid),
        actor=actor,
        data={"task_type": db_task.task_type, **data},
    )


async def _ask_agent_to_check_tasks() -> None:
    try:
        await ktp_controller.agent.utils.send_command(
            ktp_controller.messages.SimpleCommandData(
                command=ktp_controller.messages.Command.CHECK_TASKS
            )
        )
    except Exception:
        # The task is already committed, failing the request would
        # invite a duplicate. Agent finds the task by polling.
        _LOGGER.exception("failed to ask Agent to check scheduled tasks")


def _require_state(
    db_task: models.ScheduledTask,
    state: ktp_controller.scheduled_tasks.ScheduledTaskState,
) -> None:
    if db_task.state != str(state):
        raise fastapi.exceptions.HTTPException(
            409, detail=f"scheduled task is not {state} (state={db_task.state!r})"
        )


def _set_state(
    db_task: models.ScheduledTask,
    state: ktp_controller.scheduled_tasks.ScheduledTaskState,
    utcnow: datetime.datetime,
) -> None:
    db_task.state = str(state)
    db_task.state_changed_at = utcnow


@router.post(
    "/create_task",
    response_model=schemas.ScheduledTask,
    summary="Create a scheduled task",
)
async def _create_task(
    data: schemas.CreateScheduledTaskData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    utcnow = ktp_controller.utils.utcnow()

    not_before = (
        data.trigger.not_before
        if isinstance(data.trigger, ktp_controller.scheduled_tasks.WhenIdleTrigger)
        else None
    )

    db_task = models.ScheduledTask(
        dbid=None,
        task_type=str(data.payload.type),
        payload=data.payload.model_dump(),
        trigger_kind=str(data.trigger.kind),
        trigger=data.trigger.model_dump(),
        not_before=not_before,
        state=str(ktp_controller.scheduled_tasks.ScheduledTaskState.PENDING),
        state_changed_at=utcnow,
        started_at=None,
        finished_at=None,
        last_error=None,
        created_by=data.created_by,
    )
    db.add(db_task)
    db.flush()  # Assigns dbid for the event.
    _record_task_event(
        db,
        db_task,
        ktp_controller.events.EventType.SCHEDULED_TASK_CREATED,
        actor=db_task.created_by,
        payload=db_task.payload,
        trigger=db_task.trigger,
    )
    db.commit()
    db.refresh(db_task)

    if isinstance(data.trigger, ktp_controller.scheduled_tasks.ImmediateTrigger):
        await _ask_agent_to_check_tasks()

    return _serialize_db_scheduled_task(db_task)


@router.post(
    "/list_tasks",
    response_model=list[schemas.ScheduledTask],
    summary="List scheduled tasks",
)
async def _list_tasks(
    data: schemas.ListScheduledTasksData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    query = db.query(models.ScheduledTask)
    if data.state is not None:
        query = query.filter_by(state=str(data.state))

    db_tasks = query.order_by(models.ScheduledTask.dbid.asc()).all()

    return [_serialize_db_scheduled_task(db_task) for db_task in db_tasks]


@router.post(
    "/get_due_tasks",
    response_model=list[schemas.ScheduledTask],
    summary="Get scheduled tasks due to run now",
)
async def _get_due_tasks(
    data: schemas.GetDueScheduledTasksData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    utcnow = ktp_controller.utils.utcnow()

    due_conditions = [
        models.ScheduledTask.trigger_kind
        == str(ktp_controller.scheduled_tasks.ScheduledTaskTriggerKind.IMMEDIATE)
    ]
    if data.is_idle:
        due_conditions.append(
            sqlalchemy.and_(
                models.ScheduledTask.trigger_kind
                == str(
                    ktp_controller.scheduled_tasks.ScheduledTaskTriggerKind.WHEN_IDLE
                ),
                sqlalchemy.or_(
                    models.ScheduledTask.not_before.is_(None),
                    models.ScheduledTask.not_before <= utcnow,
                ),
            )
        )

    db_tasks = (
        db.query(models.ScheduledTask)
        .filter_by(state=str(ktp_controller.scheduled_tasks.ScheduledTaskState.PENDING))
        .filter(sqlalchemy.or_(*due_conditions))
        .order_by(models.ScheduledTask.dbid.asc())
        .all()
    )

    return [_serialize_db_scheduled_task(db_task) for db_task in db_tasks]


@router.post(
    "/mark_task_running",
    response_model=schemas.ScheduledTask,
    summary="Mark a pending scheduled task running",
)
async def _mark_task_running(
    data: schemas.MarkScheduledTaskRunningData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_scheduled_task_or_404(db, data.dbid)

    _require_state(db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.RUNNING, utcnow
    )
    db_task.started_at = utcnow
    _record_task_event(
        db, db_task, ktp_controller.events.EventType.SCHEDULED_TASK_RUNNING
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_scheduled_task(db_task)


@router.post(
    "/mark_task_finished",
    response_model=schemas.ScheduledTask,
    summary="Mark a running scheduled task succeeded or failed",
)
async def _mark_task_finished(
    data: schemas.MarkScheduledTaskFinishedData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_scheduled_task_or_404(db, data.dbid)

    _require_state(db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.RUNNING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(db_task, data.state, utcnow)
    db_task.finished_at = utcnow
    db_task.last_error = data.last_error
    _record_task_event(
        db,
        db_task,
        ktp_controller.events.EventType.SCHEDULED_TASK_SUCCEEDED
        if data.state == ktp_controller.scheduled_tasks.ScheduledTaskState.SUCCEEDED
        else ktp_controller.events.EventType.SCHEDULED_TASK_FAILED,
        last_error=data.last_error,
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_scheduled_task(db_task)


@router.post(
    "/cancel_task",
    response_model=schemas.ScheduledTask,
    summary="Cancel a pending scheduled task",
)
async def _cancel_task(
    data: schemas.CancelScheduledTaskData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_scheduled_task_or_404(db, data.dbid)

    _require_state(db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.CANCELLED, utcnow
    )
    db_task.finished_at = utcnow
    _record_task_event(
        db, db_task, ktp_controller.events.EventType.SCHEDULED_TASK_CANCELLED
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_scheduled_task(db_task)


@router.post(
    "/requeue_stale_running_tasks",
    response_model=int,
    summary="Requeue scheduled tasks left running after an Agent restart",
)
async def _requeue_stale_running_tasks(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> int:
    utcnow = ktp_controller.utils.utcnow()

    db_stale_tasks = (
        db.query(models.ScheduledTask)
        .filter_by(state=str(ktp_controller.scheduled_tasks.ScheduledTaskState.RUNNING))
        .all()
    )
    for db_task in db_stale_tasks:
        _set_state(
            db_task, ktp_controller.scheduled_tasks.ScheduledTaskState.PENDING, utcnow
        )
        db_task.started_at = None
        _record_task_event(
            db, db_task, ktp_controller.events.EventType.SCHEDULED_TASK_REQUEUED
        )

    db.commit()

    return len(db_stale_tasks)
