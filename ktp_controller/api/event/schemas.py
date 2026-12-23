# Standard library imports
import typing

# Third-party imports
import pydantic

# Internal imports
import ktp_controller.events
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Types:
    "DeleteOldEventsData",
    "Event",
    "ListEventsData",
]


# Types:


class Event(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    type: ktp_controller.events.EventType
    subject_id: str
    actor: str | None
    data: dict[str, typing.Any]


class ListEventsData(ktp_controller.pydantic.BaseModel):
    limit: int = pydantic.Field(default=100, ge=1, le=1000)


class DeleteOldEventsData(ktp_controller.pydantic.BaseModel):
    older_than_days: ktp_controller.pydantic.StrictNonNegativeInt
