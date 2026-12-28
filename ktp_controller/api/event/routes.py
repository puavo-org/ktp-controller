# Standard library imports
import datetime
import typing

# Third-party imports
import fastapi
import sqlalchemy.orm

# Internal imports
import ktp_controller.api.utils
import ktp_controller.utils
from ktp_controller.api import models
from ktp_controller.api.database import get_db

# Relative imports
from . import schemas
from .log import record_event

__all__ = [
    "router",
]

router = fastapi.APIRouter(tags=["event"])


@router.post(
    "/list_events",
    response_model=list[schemas.Event],
    summary="List events, newest first",
)
async def _list_events(
    data: schemas.ListEventsData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    db_events = (
        db.query(models.Event)
        .order_by(models.Event.dbid.desc())
        .limit(data.limit)
        .all()
    )

    return [
        {
            "uuid": db_event.uuid,
            "dbrow_created_at": db_event.dbrow_created_at,
            "type": db_event.type,
            "data": db_event.data,
        }
        for db_event in db_events
    ]


@router.post(
    "/record_event",
    summary="Record an event which happened outside the API",
)
async def _record_event(
    data: schemas.RecordEventData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    record_event(db, data.type, data=data.data)
    db.commit()


@router.post(
    "/delete_old_events",
    response_model=int,
    summary="Delete old events",
)
async def _delete_old_events(
    data: schemas.DeleteOldEventsData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> int:
    cutoff = ktp_controller.utils.utcnow() - datetime.timedelta(
        days=data.older_than_days
    )

    deleted_count = (
        db.query(models.Event)
        .filter(models.Event.dbrow_created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()

    if deleted_count > 0:
        ktp_controller.api.utils.nofail_vacuum(db)

    return deleted_count
