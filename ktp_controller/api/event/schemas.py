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
    "RecordEventData",
]


# Types:


class Event(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    type: ktp_controller.events.EventType
    data: dict[str, typing.Any]


class RecordEventData(ktp_controller.pydantic.BaseModel):
    # Only the events which happen outside the API. It records the
    # rest by itself.
    type: typing.Literal[
        ktp_controller.events.EventType.ABITTI2_RECOVERY_STARTED,
        ktp_controller.events.EventType.ABITTI2_RECOVERY_SUCCEEDED,
        ktp_controller.events.EventType.ABITTI2_RECOVERY_FAILED,
    ]
    data: dict[str, typing.Any]


class ListEventsData(ktp_controller.pydantic.BaseModel):
    limit: int = pydantic.Field(default=100, ge=1, le=1000)


class DeleteOldEventsData(ktp_controller.pydantic.BaseModel):
    older_than_days: ktp_controller.pydantic.StrictNonNegativeInt
