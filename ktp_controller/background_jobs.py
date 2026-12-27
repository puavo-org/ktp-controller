# Standard library imports
import datetime
import enum
import typing

# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Enums:
    "BackgroundJobState",
    "BackgroundJobType",
    # Types:
    "NoopJobArgs",
    "NoopJob",
    "InstallAbitti2JobArgs",
    "InstallAbitti2Job",
    "Job",
    "JobAdapter",
    "IdleCondition",
    "NotBeforeCondition",
    "When",
    "WhenAdapter",
    # Utils:
    "get_not_before",
    "requires_idle",
]


# Enums:


class BackgroundJobState(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    def __str__(self) -> str:
        return self.value


class BackgroundJobType(enum.StrEnum):
    """A new job type is added here, with args and job classes below
    and an Agent-side handler in agent/tasks/background_jobs.py."""

    NOOP = "noop"
    INSTALL_ABITTI2 = "install-abitti2"

    def __str__(self) -> str:
        return self.value


# Types:


class NoopJobArgs(ktp_controller.pydantic.BaseModel):
    message: str = ""


class NoopJob(ktp_controller.pydantic.BaseModel):
    """Does nothing; proves the background job pipeline end-to-end."""

    type: typing.Literal[BackgroundJobType.NOOP] = BackgroundJobType.NOOP
    args: NoopJobArgs = NoopJobArgs()


class InstallAbitti2JobArgs(ktp_controller.pydantic.BaseModel):
    # "latest" or a version like "v1.42.0". "1.42.0" is accepted too.
    version: str = pydantic.Field(pattern=r"^(latest|v?\d+\.\d+\.\d+)$")

    @pydantic.field_validator("version")
    @classmethod
    def add_version_prefix(cls, version: str) -> str:
        if version == "latest" or version.startswith("v"):
            return version
        return f"v{version}"


class InstallAbitti2Job(ktp_controller.pydantic.BaseModel):
    """Installs a version of Abitti2. Destroys all data of the server."""

    type: typing.Literal[BackgroundJobType.INSTALL_ABITTI2] = (
        BackgroundJobType.INSTALL_ABITTI2
    )
    args: InstallAbitti2JobArgs


Job = typing.Annotated[
    NoopJob | InstallAbitti2Job,
    pydantic.Field(discriminator="type"),
]
JobAdapter: pydantic.TypeAdapter[typing.Any] = pydantic.TypeAdapter(Job)


class IdleCondition(ktp_controller.pydantic.BaseModel):
    """KTP Controller is idle."""

    idle: typing.Literal[True]


class NotBeforeCondition(ktp_controller.pydantic.BaseModel):
    """The given time has been reached."""

    not_before: ktp_controller.pydantic.UTCDateTime


def _check_when(
    when: list[IdleCondition | NotBeforeCondition | str],
) -> list[IdleCondition | NotBeforeCondition | str]:
    conditions, operators = when[0::2], when[1::2]
    if (
        len(when) % 2 == 0
        or any(isinstance(condition, str) for condition in conditions)
        or any(operator != "AND" for operator in operators)
    ):
        raise ValueError('expected conditions separated by "AND"')
    if len({type(condition) for condition in conditions}) != len(conditions):
        raise ValueError("the same kind of condition is allowed only once")
    return when


# When to run a job: [condition, "AND", condition, ...].
#
# There is deliberately no way to say "immediately": what needs to
# happen now is a command (see ktp_controller.messages), not a
# background job.
When = typing.Annotated[
    list[IdleCondition | NotBeforeCondition | typing.Literal["AND"]],
    pydantic.AfterValidator(_check_when),
]
WhenAdapter: pydantic.TypeAdapter[typing.Any] = pydantic.TypeAdapter(When)


# Utils:


def requires_idle(when: list[typing.Any]) -> bool:
    return any(isinstance(condition, IdleCondition) for condition in when)


def get_not_before(when: list[typing.Any]) -> datetime.datetime | None:
    for condition in when:
        if isinstance(condition, NotBeforeCondition):
            return condition.not_before
    return None
