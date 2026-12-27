# Standard library imports
import logging
import typing

# Internal imports
import ktp_controller.agent.abitti2_install
import ktp_controller.agent.tasks.base as base
import ktp_controller.api.client
import ktp_controller.background_tasks

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "BackgroundTaskHandler",
    "HANDLERS",
    "BackgroundTasksTask",
]


BackgroundTaskHandler = typing.Callable[[typing.Any], typing.Awaitable[None]]


async def _handle_noop(args: ktp_controller.background_tasks.NoopTaskArgs) -> None:
    _LOGGER.info("Running noop background task (message=%r).", args.message)


async def _handle_install_abitti2(
    args: ktp_controller.background_tasks.InstallAbitti2TaskArgs,
) -> None:
    await ktp_controller.agent.abitti2_install.install(args.version)


# The extension point: a new task type is dispatched by adding one
# entry here, pointing at a new handler; nothing else in this module
# (or in the API, which only knows task_type as an opaque string)
# needs to change.
HANDLERS: dict[
    ktp_controller.background_tasks.BackgroundTaskType, BackgroundTaskHandler
] = {
    ktp_controller.background_tasks.BackgroundTaskType.NOOP: _handle_noop,
    ktp_controller.background_tasks.BackgroundTaskType.INSTALL_ABITTI2: (
        _handle_install_abitti2
    ),
}


class BackgroundTasksTask:
    """Polls the API for due background tasks and runs them one at a time.

    Built on periodic() rather than the CoalescingQueue producer/
    consumer pattern used elsewhere in this package: this is a plain
    "poll on an interval" task with no external trigger, and
    periodic() already awaits each tick's body before the next one
    fires, which is exactly the serialization ("at most one background
    task running at a time") this needs; no extra locking required.
    """

    def __init__(
        self,
        *,
        interval_sec: int,
        get_is_idle: typing.Callable[[], typing.Awaitable[bool]],
    ) -> None:
        self.__interval_sec = interval_sec
        self.__get_is_idle = get_is_idle

    async def __run_due_tasks(self) -> None:
        is_idle = await self.__get_is_idle()
        due_tasks = await ktp_controller.api.client.get_due_background_tasks(
            is_idle=is_idle
        )

        # Oldest first (the API already orders them that way); one at
        # a time, in sequence.
        for due_task in due_tasks:
            await self.__run_task(due_task)

    async def __run_task(self, due_task: dict[str, typing.Any]) -> None:
        task_uuid = due_task["uuid"]

        try:
            task_type = ktp_controller.background_tasks.BackgroundTaskType(
                due_task["task"]["type"]
            )
        except ValueError:
            task_type = None

        handler = HANDLERS.get(task_type) if task_type is not None else None
        if handler is None:
            _LOGGER.error(
                "No handler registered for background task %s (task_type=%r).",
                task_uuid,
                due_task["task"]["type"],
            )
            return

        try:
            running_task = await ktp_controller.api.client.mark_background_task_running(
                task_uuid
            )
        except Exception:
            _LOGGER.exception(
                "Failed to mark background task %s running; will retry next tick.",
                task_uuid,
            )
            return

        task = ktp_controller.background_tasks.TaskAdapter.validate_python(
            running_task["task"]
        )

        try:
            await handler(task.args)
        except Exception as exc:
            _LOGGER.exception(
                "Background task %s (task_type=%r) failed.", task_uuid, task_type
            )
            await ktp_controller.api.client.mark_background_task_finished(
                task_uuid,
                ktp_controller.background_tasks.BackgroundTaskState.FAILED,
                last_error=str(exc),
            )
        else:
            _LOGGER.info(
                "Background task %s (task_type=%r) succeeded.", task_uuid, task_type
            )
            await ktp_controller.api.client.mark_background_task_finished(
                task_uuid, ktp_controller.background_tasks.BackgroundTaskState.SUCCEEDED
            )

    async def run_ticker(self) -> None:
        await base.periodic(
            "background tasks",
            self.__interval_sec,
            self.__run_due_tasks,
            on_error_message="polling for due background tasks failed",
        )
