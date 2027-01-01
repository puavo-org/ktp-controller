# Standard library imports
import datetime
import logging
import typing

# Third-party imports
import fastapi
import fastapi.exceptions
import sqlalchemy.orm
import sqlalchemy.sql

# Internal imports
import ktp_controller.api.utils
import ktp_controller.utils
from ktp_controller.api import models
from ktp_controller.api.database import get_db

# Relative imports
from . import schemas

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "router",
    "abort_current_exam_package",
    "delete_current_and_next_exam_packages",
]

router = fastapi.APIRouter(tags=["exam"])


async def _save_exam_file_info(
    exam_file_info: schemas.ExamFileInfo,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> models.ExamFileInfo:
    db_exam_file_info = (
        db.query(models.ExamFileInfo)
        .filter_by(external_id=exam_file_info.external_id)
        .one_or_none()
    )
    if db_exam_file_info is None:
        db_exam_file_info = models.ExamFileInfo(
            dbid=None,
            external_id=exam_file_info.external_id,
            name=exam_file_info.name,
            size=exam_file_info.size,
            sha256=exam_file_info.sha256,
            decrypt_code=exam_file_info.decrypt_code,
            modified_at=exam_file_info.modified_at,
        )
        db.add(db_exam_file_info)
        db.flush()
        db.refresh(db_exam_file_info)
    else:
        db_exam_file_info.name = exam_file_info.name
        db_exam_file_info.size = exam_file_info.size
        db_exam_file_info.sha256 = exam_file_info.sha256
        db_exam_file_info.decrypt_code = exam_file_info.decrypt_code
        db_exam_file_info.modified_at = exam_file_info.modified_at

    return db_exam_file_info


async def _save_scheduled_exam(
    scheduled_exam: schemas.ScheduledExam,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> models.ScheduledExam:
    db_exam_file_info = await _save_exam_file_info(scheduled_exam.exam_file_info, db)

    db_scheduled_exam = (
        db.query(models.ScheduledExam)
        .filter_by(external_id=scheduled_exam.external_id)
        .one_or_none()
    )
    if db_scheduled_exam is None:
        db_scheduled_exam = models.ScheduledExam(
            dbid=None,
            exam_file_info_dbid=db_exam_file_info.dbid,
            external_id=scheduled_exam.external_id,
            exam_title=scheduled_exam.exam_title,
            start_time=scheduled_exam.start_time,
            end_time=scheduled_exam.end_time,
            modified_at=scheduled_exam.modified_at,
        )
        db.add(db_scheduled_exam)
    else:
        db_scheduled_exam.exam_file_info_dbid = db_exam_file_info.dbid
        db_scheduled_exam.exam_title = scheduled_exam.exam_title
        db_scheduled_exam.start_time = scheduled_exam.start_time
        db_scheduled_exam.end_time = scheduled_exam.end_time
        db_scheduled_exam.modified_at = scheduled_exam.modified_at

    return db_scheduled_exam


async def _save_scheduled_exam_package(
    scheduled_exam_package: schemas.ScheduledExamPackage,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> models.ScheduledExamPackage:
    scheduled_exam_external_ids = set(
        scheduled_exam_package.scheduled_exam_external_ids
    )

    db_scheduled_exam_package = (
        db.query(models.ScheduledExamPackage)
        .filter_by(external_id=scheduled_exam_package.external_id)
        .one_or_none()
    )

    if db_scheduled_exam_package is None:
        db_scheduled_exam_package = models.ScheduledExamPackage(
            dbid=None,
            external_id=scheduled_exam_package.external_id,
            start_time=scheduled_exam_package.start_time,
            end_time=scheduled_exam_package.end_time,
            lock_time=scheduled_exam_package.lock_time,
            locked=scheduled_exam_package.locked,
        )
        db.add(db_scheduled_exam_package)
        db.flush()
        db.refresh(db_scheduled_exam_package)
    else:
        # Remove old exam -> package connections
        for existing_db_scheduled_exam in db_scheduled_exam_package.scheduled_exams:
            existing_db_scheduled_exam.scheduled_exam_package_dbid = None

        db_scheduled_exam_package.start_time = scheduled_exam_package.start_time
        db_scheduled_exam_package.end_time = scheduled_exam_package.end_time
        # SQLAlchemy's typed attributes do not model nullable assignment well.
        db_scheduled_exam_package.lock_time = scheduled_exam_package.lock_time  # type: ignore[assignment]
        db_scheduled_exam_package.locked = scheduled_exam_package.locked

    for scheduled_exam_external_id in scheduled_exam_external_ids:
        db_scheduled_exam = (
            db.query(models.ScheduledExam)
            .filter_by(external_id=scheduled_exam_external_id)
            .one()
        )
        db_scheduled_exam.scheduled_exam_package_dbid = db_scheduled_exam_package.dbid

    return db_scheduled_exam_package


@router.post(
    "/save_exam_info",
    response_model=None,
    summary="Save exam info",
)
async def _save_exam_info(
    exam_info: schemas.ExamInfo,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    db_exam_info = (
        db.query(models.ExamInfo)
        .filter_by(request_id=exam_info.request_id)
        .one_or_none()
    )
    if db_exam_info is not None:
        raise fastapi.exceptions.HTTPException(
            409, detail=f"exam info {exam_info.request_id} is already saved"
        )

    db.add(
        models.ExamInfo(
            dbid=None,
            request_id=exam_info.request_id,
            raw_data=exam_info.raw_data,
        )
    )

    for scheduled_exam in exam_info.scheduled_exams:
        await _save_scheduled_exam(scheduled_exam, db)

    for scheduled_exam_package in exam_info.scheduled_exam_packages:
        await _save_scheduled_exam_package(scheduled_exam_package, db)

    db.commit()


@router.post(
    "/delete_old_exam_info",
    response_model=None,
    summary="Delete old exam info",
)
async def _delete_exam_info(
    data: schemas.DeleteOldExamInfo,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    older_than_date = (
        ktp_controller.utils.utcnow() - datetime.timedelta(days=data.older_than_days)
    ).date()

    delete_subquery = (
        db.query(models.ExamInfo.dbid)
        .order_by(models.ExamInfo.dbrow_created_at.asc())
        .filter(
            sqlalchemy.func.date(models.ExamInfo.dbrow_created_at) <= older_than_date
        )
        .subquery()
    )
    db.query(models.ExamInfo).filter(
        models.ExamInfo.dbid.in_(sqlalchemy.sql.select(delete_subquery))
    ).delete(synchronize_session="fetch")

    db.commit()

    ktp_controller.api.utils.nofail_vacuum(db)


_VALID_TRANSITIONS = {
    None: "ready",
    "ready": "running",
    "running": "stopping",
    "stopping": "stopped",
    "stopped": "archived",
}


@router.post(
    "/set_current_exam_package_state",
    response_model=schemas.ScheduledExamPackageState | None,
    summary="Set current exam package state",
)
async def _set_current_exam_package_state(
    data: schemas.SetCurrentExamPackageStateData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> str | None:
    utcnow = ktp_controller.utils.utcnow()

    db_current_exam_package = (
        db.query(models.ScheduledExamPackage)
        .filter_by(external_id=data.external_id, current=True)
        .one_or_none()
    )
    if db_current_exam_package is None:
        raise fastapi.exceptions.HTTPException(
            409, detail="scheduled exam package is not current"
        )

    # Implicitly allow self-transitions, but state_changed_at does not
    # get updated.
    if db_current_exam_package.state == data.state:
        return db_current_exam_package.state

    try:
        valid_next_state = _VALID_TRANSITIONS[db_current_exam_package.state]
    except KeyError as key_error:
        raise fastapi.exceptions.HTTPException(
            409, detail="state of the current exam package cannot be changed"
        ) from key_error

    if valid_next_state != data.state:
        raise fastapi.exceptions.HTTPException(
            409,
            detail=f"state of the current exam package cannot be changed to {data.state}",
        )

    old_state = db_current_exam_package.state

    if old_state != data.state:
        db_current_exam_package.state = data.state
        db_current_exam_package.state_changed_at = utcnow
        if data.state == "running":
            db_current_exam_package.started_at = utcnow
        elif data.state == "archived":
            db_current_exam_package.archived_at = utcnow
            db_current_exam_package.current = False
        db.commit()

    return old_state


def abort_current_exam_package(
    db: sqlalchemy.orm.Session,
    db_exam_package: models.ScheduledExamPackage,
    *,
    utcnow: datetime.datetime | None = None,
) -> None:
    """Marks db_exam_package aborted and clears `current`, mirroring
    how the "archived" transition above clears it.

    Unlike _set_current_exam_package_state(), this bypasses
    _VALID_TRANSITIONS entirely: it's meant for the `rescue` CLI
    command, which calls it directly (not over HTTP, since by the time
    it runs the API process itself has already been stopped) from
    whatever state the exam package happens to be in.

    """
    if utcnow is None:
        utcnow = ktp_controller.utils.utcnow()

    db_exam_package.aborted_at = utcnow
    db_exam_package.current = False

    db.commit()


def delete_current_and_next_exam_packages(db: sqlalchemy.orm.Session) -> list[str]:
    """Deletes the current exam package and the next ones, locked or
    not, and returns their external ids. Past and finished exam
    packages are kept, as are the exams of the deleted ones.

    A plain function, not a route: it's meant for the `rescue` CLI
    command, which runs when the API process has been stopped.

    """
    utcnow = ktp_controller.utils.utcnow()

    db_exam_packages = (
        db.query(models.ScheduledExamPackage)
        .filter(
            sqlalchemy.or_(
                models.ScheduledExamPackage.current.is_(True),
                sqlalchemy.and_(
                    models.ScheduledExamPackage.state.is_(None),
                    models.ScheduledExamPackage.end_time >= utcnow,
                ),
            )
        )
        .order_by(
            models.ScheduledExamPackage.start_time.asc(),
            models.ScheduledExamPackage.dbid.asc(),
        )
        .all()
    )
    external_ids = [db_exam_package.external_id for db_exam_package in db_exam_packages]

    for db_exam_package in db_exam_packages:
        db.delete(db_exam_package)

    db.commit()

    return external_ids


async def _get_locked_db_exam_packages(
    db: sqlalchemy.orm.Session,
) -> list[models.ScheduledExamPackage]:
    utcnow = ktp_controller.utils.utcnow()

    db_locked_exam_packages = []

    db_current_exam_package = (
        db.query(models.ScheduledExamPackage).filter_by(current=True).one_or_none()
    )
    if db_current_exam_package is not None:
        if (
            db_current_exam_package.state is None
            and db_current_exam_package.end_time < utcnow
        ):
            # The current exam package has not been even prepared yet
            # (state is not set) and it's already past its schedule:
            # => abort processing
            abort_current_exam_package(db, db_current_exam_package, utcnow=utcnow)
        else:
            db_locked_exam_packages.append(db_current_exam_package)

    db_locked_exam_packages.extend(
        db.query(models.ScheduledExamPackage)
        .filter_by(locked=True)
        .filter_by(state=None)
        .filter_by(current=False)
        .filter(
            sqlalchemy.true()
            if db_current_exam_package is None
            else models.ScheduledExamPackage.dbid != db_current_exam_package.dbid
        )
        .filter(models.ScheduledExamPackage.end_time >= utcnow)
        .order_by(
            models.ScheduledExamPackage.start_time.asc(),
            models.ScheduledExamPackage.dbid.asc(),
        )
        .all()
    )

    if len(db_locked_exam_packages) == 0:
        return []  # No locked upcoming or ongoing scheduled exam packages available.

    if not db_locked_exam_packages[0].current:
        db_locked_exam_packages[0].current = True
        db.commit()

    return db_locked_exam_packages


def _serialize_db_exam_package(
    db_exam_package: models.ScheduledExamPackage,
) -> dict[str, typing.Any]:
    return {
        "external_id": db_exam_package.external_id,
        "start_time": db_exam_package.start_time,
        "end_time": db_exam_package.end_time,
        "lock_time": db_exam_package.lock_time,
        "locked": db_exam_package.locked,
        "scheduled_exam_external_ids": [
            se.external_id for se in db_exam_package.scheduled_exams
        ],
        "state": db_exam_package.state,
        "state_changed_at": db_exam_package.state_changed_at,
        "started_at": db_exam_package.started_at,
        "archived_at": db_exam_package.archived_at,
    }


@router.post(
    "/get_locked_exam_packages",
    response_model=list[schemas.ScheduledExamPackage],
    summary="Get locked exam packages",
)
async def _get_locked_exam_packages(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    db_locked_exam_packages = await _get_locked_db_exam_packages(db)
    return [
        _serialize_db_exam_package(db_locked_exam_package)
        for db_locked_exam_package in db_locked_exam_packages
    ]


@router.post(
    "/get_current_exam_package",
    response_model=schemas.ScheduledExamPackage | None,
    summary="Get current exam package",
)
async def _get_current_exam_package(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any] | None:
    db_locked_exam_packages = await _get_locked_exam_packages(db)

    if len(db_locked_exam_packages) == 0:
        return None

    return db_locked_exam_packages[0]


async def _get_upcoming_db_exam_packages(
    db: sqlalchemy.orm.Session,
) -> list[models.ScheduledExamPackage]:
    utcnow = ktp_controller.utils.utcnow()

    return (
        db.query(models.ScheduledExamPackage)
        .filter_by(current=False)
        .filter_by(state=None)
        .filter(models.ScheduledExamPackage.end_time >= utcnow)
        .order_by(
            models.ScheduledExamPackage.start_time.asc(),
            models.ScheduledExamPackage.dbid.asc(),
        )
        .all()
    )


@router.post(
    "/get_upcoming_exam_packages",
    response_model=list[schemas.ScheduledExamPackage],
    summary="Get upcoming exam packages",
)
async def _get_upcoming_exam_packages(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    db_upcoming_exam_packages = await _get_upcoming_db_exam_packages(db)
    return [
        _serialize_db_exam_package(db_upcoming_exam_package)
        for db_upcoming_exam_package in db_upcoming_exam_packages
    ]


@router.post(
    "/get_current_exams",
    response_model=list[schemas.ScheduledExam],
    summary="Get current exams",
)
async def _get_current_exams(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    locked_db_exam_packages = await _get_locked_db_exam_packages(db)
    if len(locked_db_exam_packages) == 0:
        return []

    current_db_exam_package = locked_db_exam_packages[0]

    return sorted(
        [
            {
                "external_id": db_scheduled_exam.external_id,
                "exam_title": db_scheduled_exam.exam_title,
                "start_time": db_scheduled_exam.start_time,
                "end_time": db_scheduled_exam.end_time,
                "exam_file_info": {
                    "external_id": db_scheduled_exam.exam_file_info.external_id,
                    "name": db_scheduled_exam.exam_file_info.name,
                    "size": db_scheduled_exam.exam_file_info.size,
                    "sha256": db_scheduled_exam.exam_file_info.sha256,
                    "decrypt_code": db_scheduled_exam.exam_file_info.decrypt_code,
                    "modified_at": db_scheduled_exam.exam_file_info.modified_at,
                },
                "modified_at": db_scheduled_exam.modified_at,
            }
            for db_scheduled_exam in current_db_exam_package.scheduled_exams
        ],
        key=lambda e: (e["exam_title"], e["start_time"], e["external_id"]),
    )


@router.post(
    "/get_scheduled_exam",
    response_model=schemas.ScheduledExam | None,
    summary="Get scheduled exam",
)
async def _get_scheduled_exam(
    data: schemas.GetScheduledExamData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any] | None:
    db_scheduled_exam = (
        db.query(models.ScheduledExam)
        .filter_by(external_id=data.external_id)
        .one_or_none()
    )

    if db_scheduled_exam is None:
        return None

    return {
        "external_id": db_scheduled_exam.external_id,
        "exam_title": db_scheduled_exam.exam_title,
        "start_time": db_scheduled_exam.start_time,
        "end_time": db_scheduled_exam.end_time,
        "exam_file_info": {
            "external_id": db_scheduled_exam.exam_file_info.external_id,
            "name": db_scheduled_exam.exam_file_info.name,
            "size": db_scheduled_exam.exam_file_info.size,
            "sha256": db_scheduled_exam.exam_file_info.sha256,
            "decrypt_code": db_scheduled_exam.exam_file_info.decrypt_code,
            "modified_at": db_scheduled_exam.exam_file_info.modified_at,
        },
        "modified_at": db_scheduled_exam.modified_at,
    }


@router.post(
    "/get_scheduled_exam_package",
    response_model=schemas.ScheduledExamPackage | None,
    summary="Get scheduled exam package",
)
async def _get_scheduled_exam_package(
    data: schemas.GetScheduledExamPackageData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> dict[str, typing.Any] | None:
    db_scheduled_exam_package = (
        db.query(models.ScheduledExamPackage)
        .filter_by(external_id=data.external_id)
        .one_or_none()
    )

    if db_scheduled_exam_package is None:
        return None

    return {
        "external_id": db_scheduled_exam_package.external_id,
        "start_time": db_scheduled_exam_package.start_time,
        "end_time": db_scheduled_exam_package.end_time,
        "lock_time": db_scheduled_exam_package.lock_time,
        "locked": db_scheduled_exam_package.locked,
        "scheduled_exam_external_ids": [
            se.external_id for se in db_scheduled_exam_package.scheduled_exams
        ],
        "state": db_scheduled_exam_package.state,
        "state_changed_at": db_scheduled_exam_package.state_changed_at,
        "started_at": db_scheduled_exam_package.started_at,
        "archived_at": db_scheduled_exam_package.archived_at,
    }
