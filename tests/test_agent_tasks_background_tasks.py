import pytest

import ktp_controller.agent.tasks.background_tasks as background_tasks
import ktp_controller.background_tasks


@pytest.mark.anyio
async def test_run_due_tasks_calls_handler_and_reports_success(mocker):
    get_due_mock = mocker.patch(
        "ktp_controller.api.client.get_due_background_tasks",
        return_value=[
            {
                "uuid": "uuid-1",
                "task": {"type": "noop", "args": {"message": "hi"}},
            }
        ],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_task_running",
        return_value={
            "uuid": "uuid-1",
            "task": {"type": "noop", "args": {"message": "hi"}},
        },
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_task_finished"
    )
    handler_mock = mocker.patch.object(
        background_tasks,
        "HANDLERS",
        {ktp_controller.background_tasks.BackgroundTaskType.NOOP: mocker.AsyncMock()},
    )

    async def get_is_idle():
        return True

    task = background_tasks.BackgroundTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await task._BackgroundTasksTask__run_due_tasks()

    get_due_mock.assert_awaited_once_with(is_idle=True)
    mark_running_mock.assert_awaited_once_with("uuid-1")
    handler_mock[
        ktp_controller.background_tasks.BackgroundTaskType.NOOP
    ].assert_awaited_once()
    mark_finished_mock.assert_awaited_once_with(
        "uuid-1", ktp_controller.background_tasks.BackgroundTaskState.SUCCEEDED
    )


@pytest.mark.anyio
async def test_run_due_tasks_reports_failure_when_handler_raises(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_tasks",
        return_value=[{"uuid": "uuid-2", "task": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_background_task_running",
        return_value={"uuid": "uuid-2", "task": {"type": "noop"}},
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_task_finished"
    )

    async def failing_handler(payload):
        raise RuntimeError("boom")

    mocker.patch.object(
        background_tasks,
        "HANDLERS",
        {ktp_controller.background_tasks.BackgroundTaskType.NOOP: failing_handler},
    )

    async def get_is_idle():
        return False

    task = background_tasks.BackgroundTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await task._BackgroundTasksTask__run_due_tasks()

    mark_finished_mock.assert_awaited_once_with(
        "uuid-2",
        ktp_controller.background_tasks.BackgroundTaskState.FAILED,
        last_error="boom",
    )


@pytest.mark.anyio
async def test_run_due_tasks_skips_unknown_task_type_without_raising(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_tasks",
        return_value=[{"uuid": "uuid-3", "task": {"type": "not_a_real_type"}}],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_task_running"
    )

    async def get_is_idle():
        return True

    task = background_tasks.BackgroundTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise, and must not even try to mark the task running
    # since there is nothing registered to run it.
    await task._BackgroundTasksTask__run_due_tasks()

    mark_running_mock.assert_not_called()


@pytest.mark.anyio
async def test_run_due_tasks_skips_task_when_mark_running_fails(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_tasks",
        return_value=[{"uuid": "uuid-4", "task": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_background_task_running",
        side_effect=RuntimeError("api down"),
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_task_finished"
    )

    async def get_is_idle():
        return True

    task = background_tasks.BackgroundTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise even though mark_background_task_running failed.
    await task._BackgroundTasksTask__run_due_tasks()

    mark_finished_mock.assert_not_called()


@pytest.mark.anyio
async def test_install_abitti2_handler_installs_requested_version(mocker):
    install_mock = mocker.patch("ktp_controller.agent.abitti2_install.install")
    handler = background_tasks.HANDLERS[
        ktp_controller.background_tasks.BackgroundTaskType.INSTALL_ABITTI2
    ]

    await handler(
        ktp_controller.background_tasks.InstallAbitti2TaskArgs(version="1.42.0")
    )

    install_mock.assert_awaited_once_with("v1.42.0")
