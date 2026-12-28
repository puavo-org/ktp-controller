# Standard library imports
import logging
import typing

# Internal imports
import ktp_controller.agent.abitti2_install
import ktp_controller.agent.job_lock
import ktp_controller.agent.tasks.base as base
import ktp_controller.api.client
import ktp_controller.background_jobs

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "BackgroundJobHandler",
    "HANDLERS",
    "BackgroundJobExecutionTask",
]


BackgroundJobHandler = typing.Callable[[typing.Any], typing.Awaitable[None]]


async def _handle_noop(args: ktp_controller.background_jobs.NoopJobArgs) -> None:
    _LOGGER.info("Running noop background job (message=%r).", args.message)


async def _handle_install_abitti2(
    args: ktp_controller.background_jobs.InstallAbitti2JobArgs,
) -> None:
    await ktp_controller.agent.abitti2_install.install(args.version)


# The extension point: a new job type is dispatched by adding one
# entry here, pointing at a new handler; nothing else in this module
# (or in the API, which only knows job_type as an opaque string)
# needs to change.
HANDLERS: dict[
    ktp_controller.background_jobs.BackgroundJobType, BackgroundJobHandler
] = {
    ktp_controller.background_jobs.BackgroundJobType.NOOP: _handle_noop,
    ktp_controller.background_jobs.BackgroundJobType.INSTALL_ABITTI2: (
        _handle_install_abitti2
    ),
}


class BackgroundJobExecutionTask:
    """Polls the API for due background jobs and runs one per poll.

    Built on periodic() rather than the CoalescingQueue producer/
    consumer pattern used elsewhere in this package: this is a plain
    "poll on an interval" job with no external trigger, and
    periodic() already awaits each tick's body before the next one
    fires, which is exactly the serialization ("at most one background
    job running at a time") this needs; no extra locking required.
    """

    def __init__(
        self,
        *,
        interval_sec: int,
        get_is_idle: typing.Callable[[], typing.Awaitable[bool]],
        on_running_job_change: typing.Callable[[], None] | None = None,
    ) -> None:
        self.__interval_sec = interval_sec
        self.__get_is_idle = get_is_idle
        self.__on_running_job_change = on_running_job_change
        self.__is_running_job = False

    def is_running_job(self) -> bool:
        """Tell whether a background job is being run right now."""
        return self.__is_running_job

    def __set_is_running_job(self, is_running_job: bool) -> None:
        self.__is_running_job = is_running_job
        if self.__on_running_job_change is not None:
            self.__on_running_job_change()

    async def __run_due_jobs(self) -> None:
        is_idle = await self.__get_is_idle()
        due_jobs = await ktp_controller.api.client.get_due_background_jobs(
            is_idle=is_idle
        )

        # Oldest first (the API already orders them that way). Running
        # a job can take long, so the rest wait for the next poll to
        # have their idle condition checked again. A job which cannot
        # be run does not block the ones after it.
        for due_job in due_jobs:
            if await self.__run_job(due_job):
                break

    async def __run_job(self, due_job: dict[str, typing.Any]) -> bool:
        """Run the job. Tell whether it was taken up."""
        job_uuid = due_job["uuid"]

        try:
            job_type = ktp_controller.background_jobs.BackgroundJobType(
                due_job["job"]["type"]
            )
        except ValueError:
            job_type = None

        handler = HANDLERS.get(job_type) if job_type is not None else None
        if handler is None:
            _LOGGER.error(
                "No handler registered for background job %s (job_type=%r).",
                job_uuid,
                due_job["job"]["type"],
            )
            return False

        with ktp_controller.agent.job_lock.try_acquire() as is_locked:
            if not is_locked:
                _LOGGER.info(
                    "Not starting background job %s, KTP Controller is being "
                    "shut down.",
                    job_uuid,
                )
                return False

            self.__set_is_running_job(True)
            try:
                return await self.__run_handler(job_uuid, job_type, handler)
            finally:
                self.__set_is_running_job(False)

    async def __run_handler(
        self,
        job_uuid: str,
        job_type: ktp_controller.background_jobs.BackgroundJobType | None,
        handler: BackgroundJobHandler,
    ) -> bool:
        try:
            running_job = await ktp_controller.api.client.mark_background_job_running(
                job_uuid
            )
        except Exception:
            _LOGGER.exception(
                "Failed to mark background job %s running; will retry next tick.",
                job_uuid,
            )
            return False

        job = ktp_controller.background_jobs.JobAdapter.validate_python(
            running_job["job"]
        )

        try:
            await handler(job.args)
        except Exception as exc:
            _LOGGER.exception(
                "Background job %s (job_type=%r) failed.", job_uuid, job_type
            )
            await ktp_controller.api.client.mark_background_job_finished(
                job_uuid,
                ktp_controller.background_jobs.BackgroundJobState.FAILED,
                last_error=str(exc),
            )
        else:
            _LOGGER.info(
                "Background job %s (job_type=%r) succeeded.", job_uuid, job_type
            )
            await ktp_controller.api.client.mark_background_job_finished(
                job_uuid, ktp_controller.background_jobs.BackgroundJobState.SUCCEEDED
            )

        return True

    async def run_ticker(self) -> None:
        await base.periodic(
            "background jobs",
            self.__interval_sec,
            self.__run_due_jobs,
            on_error_message="polling for due background jobs failed",
        )
