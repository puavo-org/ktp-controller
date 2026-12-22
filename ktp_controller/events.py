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
    SCHEDULED_TASK_CREATED = "scheduled_task_created"
    SCHEDULED_TASK_RUNNING = "scheduled_task_running"
    SCHEDULED_TASK_SUCCEEDED = "scheduled_task_succeeded"
    SCHEDULED_TASK_FAILED = "scheduled_task_failed"
    SCHEDULED_TASK_CANCELLED = "scheduled_task_cancelled"
    SCHEDULED_TASK_REQUEUED = "scheduled_task_requeued"

    def __str__(self) -> str:
        return self.value
