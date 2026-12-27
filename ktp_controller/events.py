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
    BACKGROUND_TASK_CREATED = "background_task_created"
    BACKGROUND_TASK_RUNNING = "background_task_running"
    BACKGROUND_TASK_SUCCEEDED = "background_task_succeeded"
    BACKGROUND_TASK_FAILED = "background_task_failed"
    BACKGROUND_TASK_CANCELLED = "background_task_cancelled"
    BACKGROUND_TASK_REQUEUED = "background_task_requeued"

    def __str__(self) -> str:
        return self.value
