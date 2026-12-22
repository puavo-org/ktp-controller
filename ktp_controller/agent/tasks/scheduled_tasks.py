# Standard library imports
import logging
import typing

# Internal imports
import ktp_controller.agent.tasks.base as base
import ktp_controller.api.client
import ktp_controller.scheduled_tasks

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "ScheduledTaskHandler",
    "HANDLERS",
    "ScheduledTasksTask",
]


ScheduledTaskHandler = typing.Callable[[typing.Any], typing.Awaitable[None]]


async def _handle_noop(payload: ktp_controller.scheduled_tasks.NoopTaskPayload) -> None:
    _LOGGER.info("Running noop scheduled task (message=%r).", payload.message)


# The extension point: a new task type is dispatched by adding one
# entry here, pointing at a new handler; nothing else in this module
# (or in the API, which only knows task_type as an opaque string)
# needs to change.
HANDLERS: dict[
    ktp_controller.scheduled_tasks.ScheduledTaskType, ScheduledTaskHandler
] = {
    ktp_controller.scheduled_tasks.ScheduledTaskType.NOOP: _handle_noop,
}


class ScheduledTasksTask:
    """Checks the API for due scheduled tasks and runs them one at a time.

    Tasks are checked every interval_sec, and right away when
    mark_dirty() is called. A single run_ticker() loop does both, so
    at most one scheduled task is running at a time; no extra locking
    required.
    """

    def __init__(
        self,
        *,
        interval_sec: int,
        get_is_idle: typing.Callable[[], typing.Awaitable[bool]],
    ) -> None:
        self.__interval_sec = interval_sec
        self.__get_is_idle = get_is_idle
        self.__signal = base.DirtySignal()

    def mark_dirty(self) -> None:
        """Check for due tasks without waiting for the interval to pass."""
        self.__signal.mark_dirty()

    async def __run_due_tasks(self) -> None:
        is_idle = await self.__get_is_idle()
        due_tasks = await ktp_controller.api.client.get_due_scheduled_tasks(
            is_idle=is_idle
        )

        # Oldest first (the API already orders them that way); one at
        # a time, in sequence.
        for due_task in due_tasks:
            await self.__run_task(due_task)

    async def __run_task(self, due_task: dict[str, typing.Any]) -> None:
        dbid = due_task["dbid"]

        try:
            task_type = ktp_controller.scheduled_tasks.ScheduledTaskType(
                due_task["task_type"]
            )
        except ValueError:
            task_type = None

        handler = HANDLERS.get(task_type) if task_type is not None else None
        if handler is None:
            _LOGGER.error(
                "No handler registered for scheduled task %d (task_type=%r).",
                dbid,
                due_task["task_type"],
            )
            return

        try:
            running_task = await ktp_controller.api.client.mark_scheduled_task_running(
                dbid
            )
        except Exception:
            _LOGGER.exception(
                "Failed to mark scheduled task %d running; will retry next tick.", dbid
            )
            return

        payload = (
            ktp_controller.scheduled_tasks.ScheduledTaskPayloadAdapter.validate_python(
                running_task["payload"]
            )
        )

        try:
            await handler(payload)
        except Exception as exc:
            _LOGGER.exception(
                "Scheduled task %d (task_type=%r) failed.", dbid, task_type
            )
            await ktp_controller.api.client.mark_scheduled_task_finished(
                dbid,
                ktp_controller.scheduled_tasks.ScheduledTaskState.FAILED,
                last_error=str(exc),
            )
        else:
            _LOGGER.info("Scheduled task %d (task_type=%r) succeeded.", dbid, task_type)
            await ktp_controller.api.client.mark_scheduled_task_finished(
                dbid, ktp_controller.scheduled_tasks.ScheduledTaskState.SUCCEEDED
            )

    async def run_ticker(self) -> None:
        async with base.task_guard("scheduled tasks"):
            while not base.SHUTDOWN_EVENT.is_set():
                try:
                    await self.__run_due_tasks()
                except Exception:
                    _LOGGER.exception("checking for due scheduled tasks failed")
                await self.__signal.wait_dirty_or_timeout(self.__interval_sec)
