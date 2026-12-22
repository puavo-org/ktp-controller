import asyncio

import pytest

import ktp_controller.agent.tasks.scheduled_tasks as scheduled_tasks
import ktp_controller.scheduled_tasks


@pytest.mark.anyio
async def test_run_due_tasks_calls_handler_and_reports_success(mocker):
    get_due_mock = mocker.patch(
        "ktp_controller.api.client.get_due_scheduled_tasks",
        return_value=[
            {
                "dbid": 1,
                "task_type": "noop",
                "payload": {"type": "noop", "message": "hi"},
            }
        ],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_running",
        return_value={"dbid": 1, "payload": {"type": "noop", "message": "hi"}},
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_finished"
    )
    handler_mock = mocker.patch.object(
        scheduled_tasks,
        "HANDLERS",
        {ktp_controller.scheduled_tasks.ScheduledTaskType.NOOP: mocker.AsyncMock()},
    )

    async def get_is_idle():
        return True

    task = scheduled_tasks.ScheduledTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await task._ScheduledTasksTask__run_due_tasks()

    get_due_mock.assert_awaited_once_with(is_idle=True)
    mark_running_mock.assert_awaited_once_with(1)
    handler_mock[
        ktp_controller.scheduled_tasks.ScheduledTaskType.NOOP
    ].assert_awaited_once()
    mark_finished_mock.assert_awaited_once_with(
        1, ktp_controller.scheduled_tasks.ScheduledTaskState.SUCCEEDED
    )


@pytest.mark.anyio
async def test_run_due_tasks_reports_failure_when_handler_raises(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_scheduled_tasks",
        return_value=[{"dbid": 2, "task_type": "noop", "payload": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_running",
        return_value={"dbid": 2, "payload": {"type": "noop"}},
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_finished"
    )

    async def failing_handler(payload):
        raise RuntimeError("boom")

    mocker.patch.object(
        scheduled_tasks,
        "HANDLERS",
        {ktp_controller.scheduled_tasks.ScheduledTaskType.NOOP: failing_handler},
    )

    async def get_is_idle():
        return False

    task = scheduled_tasks.ScheduledTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await task._ScheduledTasksTask__run_due_tasks()

    mark_finished_mock.assert_awaited_once_with(
        2,
        ktp_controller.scheduled_tasks.ScheduledTaskState.FAILED,
        last_error="boom",
    )


@pytest.mark.anyio
async def test_run_due_tasks_skips_unknown_task_type_without_raising(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_scheduled_tasks",
        return_value=[{"dbid": 3, "task_type": "not_a_real_type", "payload": {}}],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_running"
    )

    async def get_is_idle():
        return True

    task = scheduled_tasks.ScheduledTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise, and must not even try to mark the task running
    # since there is nothing registered to run it.
    await task._ScheduledTasksTask__run_due_tasks()

    mark_running_mock.assert_not_called()


@pytest.mark.anyio
async def test_run_due_tasks_skips_task_when_mark_running_fails(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_scheduled_tasks",
        return_value=[{"dbid": 4, "task_type": "noop", "payload": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_running",
        side_effect=RuntimeError("api down"),
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_scheduled_task_finished"
    )

    async def get_is_idle():
        return True

    task = scheduled_tasks.ScheduledTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise even though mark_scheduled_task_running failed.
    await task._ScheduledTasksTask__run_due_tasks()

    mark_finished_mock.assert_not_called()


@pytest.mark.anyio
async def test_run_ticker_checks_again_when_marked_dirty_during_a_check(mocker):
    checked_twice = asyncio.Event()
    call_count = 0

    async def get_is_idle():
        return True

    task = scheduled_tasks.ScheduledTasksTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    async def get_due(*, is_idle):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            task.mark_dirty()
            raise RuntimeError("api down")
        checked_twice.set()
        return []

    mocker.patch("ktp_controller.api.client.get_due_scheduled_tasks", get_due)

    ticker = asyncio.create_task(task.run_ticker())
    try:
        await asyncio.wait_for(checked_twice.wait(), timeout=5)
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
