# Standard library imports
import datetime
import logging
import typing

# Third-party imports
import fastapi
import fastapi.exceptions
import pydantic
import sqlalchemy
import sqlalchemy.orm

import ktp_controller.background_tasks

# Internal imports
import ktp_controller.events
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

router = fastapi.APIRouter(tags=["background_task"])


def _serialize_db_background_task(
    db_task: models.BackgroundTask,
) -> dict[str, typing.Any]:
    return {
        "uuid": db_task.uuid,
        "dbrow_created_at": db_task.dbrow_created_at,
        "task": {"type": db_task.task_type, "args": db_task.args},
        "when": db_task.conditions,
        "state": db_task.state,
        "state_changed_at": db_task.state_changed_at,
        "started_at": db_task.started_at,
        "finished_at": db_task.finished_at,
        "last_error": db_task.last_error,
    }


def _get_db_background_task_or_404(
    db: sqlalchemy.orm.Session, task_uuid: pydantic.UUID4
) -> models.BackgroundTask:
    db_task = (
        db.query(models.BackgroundTask).filter_by(uuid=str(task_uuid)).one_or_none()
    )
    if db_task is None:
        raise fastapi.exceptions.HTTPException(
            404, detail=f"background task {task_uuid} not found"
        )
    return db_task


def _record_task_event(
    db: sqlalchemy.orm.Session,
    db_task: models.BackgroundTask,
    event_type: ktp_controller.events.EventType,
    **data: typing.Any,
) -> None:
    record_event(
        db,
        event_type,
        data={"task_uuid": db_task.uuid, "task_type": db_task.task_type, **data},
    )


def _require_state(
    db_task: models.BackgroundTask,
    state: ktp_controller.background_tasks.BackgroundTaskState,
) -> None:
    if db_task.state != str(state):
        raise fastapi.exceptions.HTTPException(
            409, detail=f"background task is not {state} (state={db_task.state!r})"
        )


def _set_state(
    db_task: models.BackgroundTask,
    state: ktp_controller.background_tasks.BackgroundTaskState,
    utcnow: datetime.datetime,
) -> None:
    db_task.state = str(state)
    db_task.state_changed_at = utcnow


@router.post(
    "/create_task",
    response_model=schemas.BackgroundTask,
    summary="Create a background task",
)
async def _create_task(
    data: schemas.CreateBackgroundTaskData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    utcnow = ktp_controller.utils.utcnow()

    # Only for a readable error, the database enforces this too.
    db_active_task = (
        db.query(models.BackgroundTask)
        .filter(
            models.BackgroundTask.task_type == str(data.task.type),
            models.BackgroundTask.state.in_(
                [
                    str(ktp_controller.background_tasks.BackgroundTaskState.PENDING),
                    str(ktp_controller.background_tasks.BackgroundTaskState.RUNNING),
                ]
            ),
        )
        .first()
    )
    if db_active_task is not None:
        raise fastapi.exceptions.HTTPException(
            409,
            detail=(
                f"background task {db_active_task.uuid} of type "
                f"{db_active_task.task_type!r} is already {db_active_task.state}"
            ),
        )

    db_task = models.BackgroundTask(
        dbid=None,
        task_type=str(data.task.type),
        args=data.task.args.model_dump(),
        conditions=ktp_controller.background_tasks.WhenAdapter.dump_python(data.when),
        requires_idle=ktp_controller.background_tasks.requires_idle(data.when),
        not_before=ktp_controller.background_tasks.get_not_before(data.when),
        state=str(ktp_controller.background_tasks.BackgroundTaskState.PENDING),
        state_changed_at=utcnow,
        started_at=None,
        finished_at=None,
        last_error=None,
    )
    db.add(db_task)
    db.flush()  # Assigns uuid for the event.
    _record_task_event(
        db,
        db_task,
        ktp_controller.events.EventType.BACKGROUND_TASK_CREATED,
        args=db_task.args,
        when=db_task.conditions,
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_background_task(db_task)


@router.post(
    "/list_tasks",
    response_model=list[schemas.BackgroundTask],
    summary="List background tasks",
)
async def _list_tasks(
    data: schemas.ListBackgroundTasksData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    query = db.query(models.BackgroundTask)
    if data.state is not None:
        query = query.filter_by(state=str(data.state))

    db_tasks = query.order_by(models.BackgroundTask.dbid.asc()).all()

    return [_serialize_db_background_task(db_task) for db_task in db_tasks]


@router.post(
    "/get_due_tasks",
    response_model=list[schemas.BackgroundTask],
    summary="Get background tasks due to run now",
)
async def _get_due_tasks(
    data: schemas.GetDueBackgroundTasksData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    utcnow = ktp_controller.utils.utcnow()

    query = (
        db.query(models.BackgroundTask)
        .filter_by(
            state=str(ktp_controller.background_tasks.BackgroundTaskState.PENDING)
        )
        .filter(
            sqlalchemy.or_(
                models.BackgroundTask.not_before.is_(None),
                models.BackgroundTask.not_before <= utcnow,
            )
        )
    )
    if not data.is_idle:
        query = query.filter(models.BackgroundTask.requires_idle.is_(False))

    db_tasks = query.order_by(models.BackgroundTask.dbid.asc()).all()

    return [_serialize_db_background_task(db_task) for db_task in db_tasks]


@router.post(
    "/mark_task_running",
    response_model=schemas.BackgroundTask,
    summary="Mark a pending background task running",
)
async def _mark_task_running(
    data: schemas.MarkBackgroundTaskRunningData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_background_task_or_404(db, data.uuid)

    _require_state(db_task, ktp_controller.background_tasks.BackgroundTaskState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_task, ktp_controller.background_tasks.BackgroundTaskState.RUNNING, utcnow
    )
    db_task.started_at = utcnow
    _record_task_event(
        db, db_task, ktp_controller.events.EventType.BACKGROUND_TASK_RUNNING
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_background_task(db_task)


@router.post(
    "/mark_task_finished",
    response_model=schemas.BackgroundTask,
    summary="Mark a running background task succeeded or failed",
)
async def _mark_task_finished(
    data: schemas.MarkBackgroundTaskFinishedData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_background_task_or_404(db, data.uuid)

    _require_state(db_task, ktp_controller.background_tasks.BackgroundTaskState.RUNNING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(db_task, data.state, utcnow)
    db_task.finished_at = utcnow
    db_task.last_error = data.last_error
    _record_task_event(
        db,
        db_task,
        ktp_controller.events.EventType.BACKGROUND_TASK_SUCCEEDED
        if data.state == ktp_controller.background_tasks.BackgroundTaskState.SUCCEEDED
        else ktp_controller.events.EventType.BACKGROUND_TASK_FAILED,
        last_error=data.last_error,
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_background_task(db_task)


@router.post(
    "/cancel_task",
    response_model=schemas.BackgroundTask,
    summary="Cancel a pending background task",
)
async def _cancel_task(
    data: schemas.CancelBackgroundTaskData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_task = _get_db_background_task_or_404(db, data.uuid)

    _require_state(db_task, ktp_controller.background_tasks.BackgroundTaskState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_task, ktp_controller.background_tasks.BackgroundTaskState.CANCELLED, utcnow
    )
    db_task.finished_at = utcnow
    _record_task_event(
        db, db_task, ktp_controller.events.EventType.BACKGROUND_TASK_CANCELLED
    )
    db.commit()
    db.refresh(db_task)

    return _serialize_db_background_task(db_task)


@router.post(
    "/requeue_stale_running_tasks",
    response_model=int,
    summary="Requeue background tasks left running after an Agent restart",
)
async def _requeue_stale_running_tasks(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> int:
    utcnow = ktp_controller.utils.utcnow()

    db_stale_tasks = (
        db.query(models.BackgroundTask)
        .filter_by(
            state=str(ktp_controller.background_tasks.BackgroundTaskState.RUNNING)
        )
        .all()
    )
    for db_task in db_stale_tasks:
        _set_state(
            db_task, ktp_controller.background_tasks.BackgroundTaskState.PENDING, utcnow
        )
        db_task.started_at = None
        _record_task_event(
            db, db_task, ktp_controller.events.EventType.BACKGROUND_TASK_REQUEUED
        )

    db.commit()

    return len(db_stale_tasks)
