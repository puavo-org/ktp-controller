import pytest

import ktp_controller.agent.disk_space as disk_space
from ktp_controller import DATADIR, WORKDIR

_THRESHOLD = 1_073_741_824


def _stats(dirpath, free):
    return [{"dirpath": dirpath, "is_mountpoint": False, "free": free}]


def test_is_disk_space_critical_true_when_datadir_free_below_threshold():
    stats = _stats(DATADIR, _THRESHOLD - 1)
    assert disk_space.is_disk_space_critical(stats, threshold_bytes=_THRESHOLD)


def test_is_disk_space_critical_true_when_workdir_free_below_threshold():
    stats = _stats(WORKDIR, _THRESHOLD - 1)
    assert disk_space.is_disk_space_critical(stats, threshold_bytes=_THRESHOLD)


def test_is_disk_space_critical_false_when_above_threshold():
    stats = _stats(DATADIR, _THRESHOLD + 1)
    assert not disk_space.is_disk_space_critical(stats, threshold_bytes=_THRESHOLD)


def test_is_disk_space_critical_ignores_unrelated_mountpoints():
    stats = [
        {"dirpath": "/some/other/mount", "is_mountpoint": True, "free": 0},
        {"dirpath": DATADIR, "is_mountpoint": False, "free": _THRESHOLD + 1},
    ]
    assert not disk_space.is_disk_space_critical(stats, threshold_bytes=_THRESHOLD)


@pytest.mark.anyio
async def test_monitor_and_cleanup_runs_emergency_cleanup_when_critical(mocker):
    mocker.patch(
        "ktp_controller.os.get_disk_usage_stats",
        return_value=_stats(DATADIR, 0),
    )
    emergency_cleanup_mock = mocker.patch(
        "ktp_controller.agent.disk_space.emergency_cleanup", mocker.AsyncMock()
    )

    await disk_space.monitor_and_cleanup()

    emergency_cleanup_mock.assert_awaited_once()


@pytest.mark.anyio
async def test_monitor_and_cleanup_skips_emergency_cleanup_when_not_critical(mocker):
    mocker.patch(
        "ktp_controller.os.get_disk_usage_stats",
        return_value=_stats(DATADIR, _THRESHOLD + 1),
    )
    emergency_cleanup_mock = mocker.patch(
        "ktp_controller.agent.disk_space.emergency_cleanup", mocker.AsyncMock()
    )

    await disk_space.monitor_and_cleanup()

    emergency_cleanup_mock.assert_not_awaited()


@pytest.mark.anyio
async def test_emergency_cleanup_continues_after_one_step_fails(mocker):
    cleanup_rotated_logs_mock = mocker.patch(
        "ktp_controller.abitti2.naksu2.cleanup_rotated_logs",
        side_effect=RuntimeError("boom"),
    )
    cleanup_old_exam_files_mock = mocker.patch(
        "ktp_controller.agent.files.cleanup_old_exam_files"
    )
    cleanup_answers_mock = mocker.patch(
        "ktp_controller.agent.files.cleanup_every_other_archived_nonfinal_answers_file"
    )

    await disk_space.emergency_cleanup()

    cleanup_rotated_logs_mock.assert_called_once()
    cleanup_old_exam_files_mock.assert_called_once_with(
        mtime_older_than_days=14, deleted_paths=mocker.ANY
    )
    cleanup_answers_mock.assert_called_once_with(deleted_paths=mocker.ANY)
