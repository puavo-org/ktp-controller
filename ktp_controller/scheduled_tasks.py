# Standard library imports
import enum
import typing

# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Enums:
    "ScheduledTaskState",
    "ScheduledTaskTriggerKind",
    "ScheduledTaskType",
    # Types:
    "WhenIdleTrigger",
    "ScheduledTaskTrigger",
    "ScheduledTaskTriggerAdapter",
    "NoopTaskPayload",
    "InstallAbitti2TaskPayload",
    "ScheduledTaskPayload",
    "ScheduledTaskPayloadAdapter",
]


# Enums:


class ScheduledTaskState(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    def __str__(self) -> str:
        return self.value


class ScheduledTaskTriggerKind(enum.StrEnum):
    WHEN_IDLE = "when_idle"

    def __str__(self) -> str:
        return self.value


class ScheduledTaskType(enum.StrEnum):
    """A new task type is added here, with a payload class below and
    an Agent-side handler in agent/tasks/scheduled_tasks.py."""

    NOOP = "noop"
    INSTALL_ABITTI2 = "install-abitti2"

    def __str__(self) -> str:
        return self.value


# Types:


class WhenIdleTrigger(ktp_controller.pydantic.BaseModel):
    kind: typing.Literal[ScheduledTaskTriggerKind.WHEN_IDLE] = (
        ScheduledTaskTriggerKind.WHEN_IDLE
    )
    not_before: ktp_controller.pydantic.UTCDateTime | None = None


# Only one member today. Adding a second trigger turns this into
# `typing.Annotated[WhenIdleTrigger | NewTrigger, pydantic.Field(discriminator="kind")]`.
# There is deliberately no immediate trigger: what needs to happen now
# is a command (see ktp_controller.messages), not a scheduled task.
ScheduledTaskTrigger = WhenIdleTrigger
ScheduledTaskTriggerAdapter: pydantic.TypeAdapter[typing.Any] = pydantic.TypeAdapter(
    ScheduledTaskTrigger
)


class NoopTaskPayload(ktp_controller.pydantic.BaseModel):
    """Does nothing; proves the scheduling pipeline end-to-end."""

    type: typing.Literal[ScheduledTaskType.NOOP] = ScheduledTaskType.NOOP
    message: str = ""


class InstallAbitti2TaskPayload(ktp_controller.pydantic.BaseModel):
    """Installs a version of Abitti2. Destroys all data of the server."""

    type: typing.Literal[ScheduledTaskType.INSTALL_ABITTI2] = (
        ScheduledTaskType.INSTALL_ABITTI2
    )
    # "latest" or a version like "v1.42.0". "1.42.0" is accepted too.
    version: str = pydantic.Field(pattern=r"^(latest|v?\d+\.\d+\.\d+)$")

    @pydantic.field_validator("version")
    @classmethod
    def add_version_prefix(cls, version: str) -> str:
        if version == "latest" or version.startswith("v"):
            return version
        return f"v{version}"


ScheduledTaskPayload = typing.Annotated[
    NoopTaskPayload | InstallAbitti2TaskPayload,
    pydantic.Field(discriminator="type"),
]
ScheduledTaskPayloadAdapter: pydantic.TypeAdapter[typing.Any] = pydantic.TypeAdapter(
    ScheduledTaskPayload
)
