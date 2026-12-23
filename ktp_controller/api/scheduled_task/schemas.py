# Standard library imports
from typing import Self

# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic
import ktp_controller.scheduled_tasks

# Relative imports


__all__ = [
    # Types:
    "CancelScheduledTaskData",
    "CreateScheduledTaskData",
    "GetDueScheduledTasksData",
    "ListScheduledTasksData",
    "MarkScheduledTaskFinishedData",
    "MarkScheduledTaskRunningData",
    "ScheduledTask",
]


# Types:


class CreateScheduledTaskData(ktp_controller.pydantic.BaseModel):
    payload: ktp_controller.scheduled_tasks.ScheduledTaskPayload
    trigger: ktp_controller.scheduled_tasks.ScheduledTaskTrigger
    created_by: str | None = None


class ScheduledTask(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    task_type: ktp_controller.scheduled_tasks.ScheduledTaskType
    payload: ktp_controller.scheduled_tasks.ScheduledTaskPayload
    trigger_kind: ktp_controller.scheduled_tasks.ScheduledTaskTriggerKind
    trigger: ktp_controller.scheduled_tasks.ScheduledTaskTrigger
    not_before: ktp_controller.pydantic.UTCDateTime | None
    state: ktp_controller.scheduled_tasks.ScheduledTaskState
    state_changed_at: ktp_controller.pydantic.DateTime
    started_at: ktp_controller.pydantic.DateTime | None
    finished_at: ktp_controller.pydantic.DateTime | None
    last_error: str | None
    created_by: str | None


class ListScheduledTasksData(ktp_controller.pydantic.BaseModel):
    state: ktp_controller.scheduled_tasks.ScheduledTaskState | None = None


class GetDueScheduledTasksData(ktp_controller.pydantic.BaseModel):
    is_idle: bool


class MarkScheduledTaskRunningData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4


class MarkScheduledTaskFinishedData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    state: ktp_controller.scheduled_tasks.ScheduledTaskState
    last_error: str | None = None

    @pydantic.model_validator(mode="after")
    def check_state(self) -> Self:
        if self.state not in (
            ktp_controller.scheduled_tasks.ScheduledTaskState.SUCCEEDED,
            ktp_controller.scheduled_tasks.ScheduledTaskState.FAILED,
        ):
            raise ValueError("state must be succeeded or failed", self.state)
        return self

    @pydantic.model_validator(mode="after")
    def check_last_error(self) -> Self:
        if (
            self.last_error is not None
            and self.state != ktp_controller.scheduled_tasks.ScheduledTaskState.FAILED
        ):
            raise ValueError("last_error is allowed only in failed state", self.state)
        return self


class CancelScheduledTaskData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
