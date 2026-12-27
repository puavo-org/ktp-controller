# Standard library imports
from typing import Self

# Third-party imports
import pydantic

import ktp_controller.background_jobs

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Types:
    "CancelBackgroundJobData",
    "CreateBackgroundJobData",
    "GetDueBackgroundJobsData",
    "ListBackgroundJobsData",
    "MarkBackgroundJobFinishedData",
    "MarkBackgroundJobRunningData",
    "BackgroundJob",
]


# Types:


class CreateBackgroundJobData(ktp_controller.pydantic.BaseModel):
    job: ktp_controller.background_jobs.Job
    when: ktp_controller.background_jobs.When

    @pydantic.model_validator(mode="after")
    def check_install_requires_idle(self) -> Self:
        # Installing wipes the server, which must not happen during exams.
        if (
            self.job.type
            == ktp_controller.background_jobs.BackgroundJobType.INSTALL_ABITTI2
            and not ktp_controller.background_jobs.requires_idle(self.when)
        ):
            raise ValueError(f'{self.job.type} requires {{"idle": true}} in "when"')
        return self


class BackgroundJob(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    dbrow_created_at: ktp_controller.pydantic.DateTime
    job: ktp_controller.background_jobs.Job
    when: ktp_controller.background_jobs.When
    state: ktp_controller.background_jobs.BackgroundJobState
    state_changed_at: ktp_controller.pydantic.DateTime
    started_at: ktp_controller.pydantic.DateTime | None
    finished_at: ktp_controller.pydantic.DateTime | None
    last_error: str | None


class ListBackgroundJobsData(ktp_controller.pydantic.BaseModel):
    state: ktp_controller.background_jobs.BackgroundJobState | None = None


class GetDueBackgroundJobsData(ktp_controller.pydantic.BaseModel):
    is_idle: bool


class MarkBackgroundJobRunningData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4


class MarkBackgroundJobFinishedData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
    state: ktp_controller.background_jobs.BackgroundJobState
    last_error: str | None = None

    @pydantic.model_validator(mode="after")
    def check_state(self) -> Self:
        if self.state not in (
            ktp_controller.background_jobs.BackgroundJobState.SUCCEEDED,
            ktp_controller.background_jobs.BackgroundJobState.FAILED,
        ):
            raise ValueError("state must be succeeded or failed", self.state)
        return self

    @pydantic.model_validator(mode="after")
    def check_last_error(self) -> Self:
        if (
            self.last_error is not None
            and self.state != ktp_controller.background_jobs.BackgroundJobState.FAILED
        ):
            raise ValueError("last_error is allowed only in failed state", self.state)
        return self


class CancelBackgroundJobData(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4
