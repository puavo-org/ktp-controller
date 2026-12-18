# Standard library imports
import functools
import logging

# Internal imports
import ktp_controller.agent.disk_space
import ktp_controller.agent.tasks.base as base

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "DiskSpaceMonitorTask",
]


class DiskSpaceMonitorTask:
    def __init__(self, *, interval_sec: int) -> None:
        self.__interval_sec = interval_sec

    async def run_ticker(self) -> None:
        await base.periodic(
            "disk space monitor",
            self.__interval_sec,
            functools.partial(
                ktp_controller.agent.disk_space.monitor_and_cleanup, logger=_LOGGER
            ),
            on_error_message="disk space monitor failed",
        )
