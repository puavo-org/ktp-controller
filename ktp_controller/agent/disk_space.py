# Standard library imports
import asyncio
import functools
import logging
import typing

# Internal imports
import ktp_controller.abitti2.naksu2
import ktp_controller.agent.files
import ktp_controller.os
from ktp_controller import DATADIR, SETTINGS, WORKDIR

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "is_disk_space_critical",
    "emergency_cleanup",
    "monitor_and_cleanup",
]


def is_disk_space_critical(
    stats: list[dict[str, typing.Any]], *, threshold_bytes: int
) -> bool:
    return any(
        stat["dirpath"] in (DATADIR, WORKDIR) and stat["free"] < threshold_bytes
        for stat in stats
    )


async def emergency_cleanup(logger: logging.Logger | None = None) -> None:
    def _cleanup_rotated_logs(*, deleted_paths: set[str] | None = None) -> None:
        ktp_controller.abitti2.naksu2.cleanup_rotated_logs(
            deleted_log_filepaths=deleted_paths
        )

    for label, func in (
        ("rotated log files", _cleanup_rotated_logs),
        (
            "old exam files",
            functools.partial(
                ktp_controller.agent.files.cleanup_old_exam_files,
                mtime_older_than_days=14,
            ),
        ),
        (
            "archived non-final answers files",
            ktp_controller.agent.files.cleanup_every_other_archived_nonfinal_answers_file,
        ),
    ):
        deleted_paths: set[str] = set()
        try:
            await asyncio.to_thread(func, deleted_paths=deleted_paths)
        except Exception:
            if logger is not None:
                logger.exception("Emergency cleanup failed to delete some %s", label)

        if logger is not None:
            logger.warning("Emergency cleanup deleted %d %s", len(deleted_paths), label)


async def monitor_and_cleanup(logger: logging.Logger | None = None) -> None:
    stats = await asyncio.to_thread(ktp_controller.os.get_disk_usage_stats)

    if not is_disk_space_critical(
        stats, threshold_bytes=SETTINGS.disk_space_emergency_free_bytes_threshold
    ):
        return

    if logger is not None:
        logger.warning(
            "Disk space is critically low (below %d bytes free on DATADIR or "
            "WORKDIR), running emergency cleanup...",
            SETTINGS.disk_space_emergency_free_bytes_threshold,
        )

    await emergency_cleanup(logger=logger)
