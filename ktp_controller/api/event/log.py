# Standard library imports
import typing

# Third-party imports
import sqlalchemy.orm

# Internal imports
import ktp_controller.events
from ktp_controller.api import models

# Relative imports


__all__ = [
    "record_event",
]


def record_event(
    db: sqlalchemy.orm.Session,
    event_type: ktp_controller.events.EventType,
    subject_id: str,
    *,
    actor: str | None = None,
    data: dict[str, typing.Any] | None = None,
) -> None:
    """Adds an event to the session. Committing is up to the caller, so
    that an event can share the transaction of the change it describes."""
    db.add(
        models.Event(
            type=str(event_type),
            subject_id=subject_id,
            actor=actor,
            data={} if data is None else data,
        )
    )
