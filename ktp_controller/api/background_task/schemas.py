# Standard library imports
from typing import Self

# Third-party imports
import pydantic

import ktp_controller.background_tasks

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Types:
    "CancelBackgroundTaskData",
    "CreateBackgroundTaskData",
    "GetDueBackgroundTasksData",
    "ListBackgroundTasksData",
    "MarkBackgroundTaskFinishedData",
    "MarkBackgroundTaskRunningData",
    "BackgroundTask",
]


# Types:


class CreateBackgroundTaskData(ktp_controller.pydantic.BaseModel):
    task: ktp_controller.background_tasks.Task
    when: ktp_controller.background_tasks.When

    @pydantic.model_validator(mode="after")
    def check_install_requires_idle(self) -> Self:
        # Installing wipes the server, which must not happen during exams.
        if (
            self.task.type
            == ktp_controller.background_tasks.BackgroundTaskType.INSTALL_ABITTI2
            and not ktp_controller.background_tasks.requires_idle(self.when)
        ):
            raise ValueError(f'{self.task.type} requires {{"idle": true}} in "when"')
        return self


class BackgroundTask(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    task: ktp_controller.background_tasks.Task
    when: ktp_controller.background_tasks.When
    state: ktp_controller.background_tasks.BackgroundTaskState
    state_changed_at: ktp_controller.pydantic.DateTime
    started_at: ktp_controller.pydantic.DateTime | None
    finished_at: ktp_controller.pydantic.DateTime | None
    last_error: str | None


class ListBackgroundTasksData(ktp_controller.pydantic.BaseModel):
    state: ktp_controller.background_tasks.BackgroundTaskState | None = None


class GetDueBackgroundTasksData(ktp_controller.pydantic.BaseModel):
    is_idle: bool


class MarkBackgroundTaskRunningData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4


class MarkBackgroundTaskFinishedData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    state: ktp_controller.background_tasks.BackgroundTaskState
    last_error: str | None = None

    @pydantic.model_validator(mode="after")
    def check_state(self) -> Self:
        if self.state not in (
            ktp_controller.background_tasks.BackgroundTaskState.SUCCEEDED,
            ktp_controller.background_tasks.BackgroundTaskState.FAILED,
        ):
            raise ValueError("state must be succeeded or failed", self.state)
        return self

    @pydantic.model_validator(mode="after")
    def check_last_error(self) -> Self:
        if (
            self.last_error is not None
            and self.state != ktp_controller.background_tasks.BackgroundTaskState.FAILED
        ):
            raise ValueError("last_error is allowed only in failed state", self.state)
        return self


class CancelBackgroundTaskData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
