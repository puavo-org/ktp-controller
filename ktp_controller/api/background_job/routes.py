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

import ktp_controller.background_jobs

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

router = fastapi.APIRouter(tags=["background_job"])


def _serialize_db_background_job(
    db_job: models.BackgroundJob,
) -> dict[str, typing.Any]:
    return {
        "uuid": db_job.uuid,
        "dbrow_created_at": db_job.dbrow_created_at,
        "job": {"type": db_job.job_type, "args": db_job.args},
        "when": db_job.conditions,
        "state": db_job.state,
        "state_changed_at": db_job.state_changed_at,
        "started_at": db_job.started_at,
        "finished_at": db_job.finished_at,
        "last_error": db_job.last_error,
    }


def _get_db_background_job_or_404(
    db: sqlalchemy.orm.Session, job_uuid: pydantic.UUID4
) -> models.BackgroundJob:
    db_job = db.query(models.BackgroundJob).filter_by(uuid=str(job_uuid)).one_or_none()
    if db_job is None:
        raise fastapi.exceptions.HTTPException(
            404, detail=f"background job {job_uuid} not found"
        )
    return db_job


def _record_job_event(
    db: sqlalchemy.orm.Session,
    db_job: models.BackgroundJob,
    event_type: ktp_controller.events.EventType,
    **data: typing.Any,
) -> None:
    record_event(
        db,
        event_type,
        data={"job_uuid": db_job.uuid, "job_type": db_job.job_type, **data},
    )


def _require_state(
    db_job: models.BackgroundJob,
    state: ktp_controller.background_jobs.BackgroundJobState,
) -> None:
    if db_job.state != str(state):
        raise fastapi.exceptions.HTTPException(
            409, detail=f"background job is not {state} (state={db_job.state!r})"
        )


def _set_state(
    db_job: models.BackgroundJob,
    state: ktp_controller.background_jobs.BackgroundJobState,
    utcnow: datetime.datetime,
) -> None:
    db_job.state = str(state)
    db_job.state_changed_at = utcnow


@router.post(
    "/create_job",
    response_model=schemas.BackgroundJob,
    summary="Create a background job",
)
async def _create_job(
    data: schemas.CreateBackgroundJobData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    utcnow = ktp_controller.utils.utcnow()

    # Only for a readable error, the database enforces this too.
    db_active_job = (
        db.query(models.BackgroundJob)
        .filter(
            models.BackgroundJob.job_type == str(data.job.type),
            models.BackgroundJob.state.in_(
                [
                    str(ktp_controller.background_jobs.BackgroundJobState.PENDING),
                    str(ktp_controller.background_jobs.BackgroundJobState.RUNNING),
                ]
            ),
        )
        .first()
    )
    if db_active_job is not None:
        raise fastapi.exceptions.HTTPException(
            409,
            detail=(
                f"background job {db_active_job.uuid} of type "
                f"{db_active_job.job_type!r} is already {db_active_job.state}"
            ),
        )

    db_job = models.BackgroundJob(
        dbid=None,
        job_type=str(data.job.type),
        args=data.job.args.model_dump(),
        conditions=ktp_controller.background_jobs.WhenAdapter.dump_python(data.when),
        requires_idle=ktp_controller.background_jobs.requires_idle(data.when),
        not_before=ktp_controller.background_jobs.get_not_before(data.when),
        state=str(ktp_controller.background_jobs.BackgroundJobState.PENDING),
        state_changed_at=utcnow,
        started_at=None,
        finished_at=None,
        last_error=None,
    )
    db.add(db_job)
    db.flush()  # Assigns uuid for the event.
    _record_job_event(
        db,
        db_job,
        ktp_controller.events.EventType.BACKGROUND_JOB_CREATED,
        args=db_job.args,
        when=db_job.conditions,
    )
    db.commit()
    db.refresh(db_job)

    return _serialize_db_background_job(db_job)


@router.post(
    "/list_jobs",
    response_model=list[schemas.BackgroundJob],
    summary="List background jobs",
)
async def _list_jobs(
    data: schemas.ListBackgroundJobsData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    query = db.query(models.BackgroundJob)
    if data.state is not None:
        query = query.filter_by(state=str(data.state))

    db_jobs = query.order_by(models.BackgroundJob.dbid.asc()).all()

    return [_serialize_db_background_job(db_job) for db_job in db_jobs]


@router.post(
    "/get_due_jobs",
    response_model=list[schemas.BackgroundJob],
    summary="Get background jobs due to run now",
)
async def _get_due_jobs(
    data: schemas.GetDueBackgroundJobsData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    utcnow = ktp_controller.utils.utcnow()

    query = (
        db.query(models.BackgroundJob)
        .filter_by(state=str(ktp_controller.background_jobs.BackgroundJobState.PENDING))
        .filter(
            sqlalchemy.or_(
                models.BackgroundJob.not_before.is_(None),
                models.BackgroundJob.not_before <= utcnow,
            )
        )
    )
    if not data.is_idle:
        query = query.filter(models.BackgroundJob.requires_idle.is_(False))

    db_jobs = query.order_by(models.BackgroundJob.dbid.asc()).all()

    return [_serialize_db_background_job(db_job) for db_job in db_jobs]


@router.post(
    "/mark_job_running",
    response_model=schemas.BackgroundJob,
    summary="Mark a pending background job running",
)
async def _mark_job_running(
    data: schemas.MarkBackgroundJobRunningData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_job = _get_db_background_job_or_404(db, data.uuid)

    _require_state(db_job, ktp_controller.background_jobs.BackgroundJobState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_job, ktp_controller.background_jobs.BackgroundJobState.RUNNING, utcnow
    )
    db_job.started_at = utcnow
    _record_job_event(
        db, db_job, ktp_controller.events.EventType.BACKGROUND_JOB_RUNNING
    )
    db.commit()
    db.refresh(db_job)

    return _serialize_db_background_job(db_job)


@router.post(
    "/mark_job_finished",
    response_model=schemas.BackgroundJob,
    summary="Mark a running background job succeeded or failed",
)
async def _mark_job_finished(
    data: schemas.MarkBackgroundJobFinishedData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_job = _get_db_background_job_or_404(db, data.uuid)

    _require_state(db_job, ktp_controller.background_jobs.BackgroundJobState.RUNNING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(db_job, data.state, utcnow)
    db_job.finished_at = utcnow
    db_job.last_error = data.last_error
    _record_job_event(
        db,
        db_job,
        ktp_controller.events.EventType.BACKGROUND_JOB_SUCCEEDED
        if data.state == ktp_controller.background_jobs.BackgroundJobState.SUCCEEDED
        else ktp_controller.events.EventType.BACKGROUND_JOB_FAILED,
        last_error=data.last_error,
    )
    db.commit()
    db.refresh(db_job)

    return _serialize_db_background_job(db_job)


@router.post(
    "/cancel_job",
    response_model=schemas.BackgroundJob,
    summary="Cancel a pending background job",
)
async def _cancel_job(
    data: schemas.CancelBackgroundJobData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any]:
    db_job = _get_db_background_job_or_404(db, data.uuid)

    _require_state(db_job, ktp_controller.background_jobs.BackgroundJobState.PENDING)

    utcnow = ktp_controller.utils.utcnow()
    _set_state(
        db_job, ktp_controller.background_jobs.BackgroundJobState.CANCELLED, utcnow
    )
    db_job.finished_at = utcnow
    _record_job_event(
        db, db_job, ktp_controller.events.EventType.BACKGROUND_JOB_CANCELLED
    )
    db.commit()
    db.refresh(db_job)

    return _serialize_db_background_job(db_job)


@router.post(
    "/requeue_stale_running_jobs",
    response_model=int,
    summary="Requeue background jobs left running after an Agent restart",
)
async def _requeue_stale_running_jobs(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> int:
    utcnow = ktp_controller.utils.utcnow()

    db_stale_jobs = (
        db.query(models.BackgroundJob)
        .filter_by(state=str(ktp_controller.background_jobs.BackgroundJobState.RUNNING))
        .all()
    )
    for db_job in db_stale_jobs:
        _set_state(
            db_job, ktp_controller.background_jobs.BackgroundJobState.PENDING, utcnow
        )
        db_job.started_at = None
        _record_job_event(
            db, db_job, ktp_controller.events.EventType.BACKGROUND_JOB_REQUEUED
        )

    db.commit()

    return len(db_stale_jobs)
