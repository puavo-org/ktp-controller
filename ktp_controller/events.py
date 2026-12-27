# Standard library imports
import enum

# Relative imports


__all__ = [
    # Enums:
    "EventType",
]


# Enums:


class EventType(enum.StrEnum):
    COMMAND_SENT = "command_sent"
    COMMAND_UNDELIVERED = "command_undelivered"
    COMMAND_FINISHED = "command_finished"
    BACKGROUND_JOB_CREATED = "background_job_created"
    BACKGROUND_JOB_RUNNING = "background_job_running"
    BACKGROUND_JOB_SUCCEEDED = "background_job_succeeded"
    BACKGROUND_JOB_FAILED = "background_job_failed"
    BACKGROUND_JOB_CANCELLED = "background_job_cancelled"
    BACKGROUND_JOB_REQUEUED = "background_job_requeued"

    def __str__(self) -> str:
        return self.value
