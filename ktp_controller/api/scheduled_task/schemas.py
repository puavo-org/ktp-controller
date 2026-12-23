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
    task: ktp_controller.scheduled_tasks.Task
    when: ktp_controller.scheduled_tasks.When

    @pydantic.model_validator(mode="after")
    def check_install_requires_idle(self) -> Self:
        # Installing wipes the server, which must not happen during exams.
        if (
            self.task.type
            == ktp_controller.scheduled_tasks.ScheduledTaskType.INSTALL_ABITTI2
            and not ktp_controller.scheduled_tasks.requires_idle(self.when)
        ):
            raise ValueError(f'{self.task.type} requires {{"idle": true}} in "when"')
        return self


class ScheduledTask(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    task: ktp_controller.scheduled_tasks.Task
    when: ktp_controller.scheduled_tasks.When
    state: ktp_controller.scheduled_tasks.ScheduledTaskState
    state_changed_at: ktp_controller.pydantic.DateTime
    started_at: ktp_controller.pydantic.DateTime | None
    finished_at: ktp_controller.pydantic.DateTime | None
    last_error: str | None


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
