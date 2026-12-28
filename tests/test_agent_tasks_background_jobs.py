import pytest

import ktp_controller.agent.job_lock
import ktp_controller.agent.tasks.background_jobs as background_jobs
import ktp_controller.background_jobs


@pytest.mark.anyio
async def test_run_due_jobs_calls_handler_and_reports_success(mocker):
    get_due_mock = mocker.patch(
        "ktp_controller.api.client.get_due_background_jobs",
        return_value=[
            {
                "uuid": "uuid-1",
                "job": {"type": "noop", "args": {"message": "hi"}},
            }
        ],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_job_running",
        return_value={
            "uuid": "uuid-1",
            "job": {"type": "noop", "args": {"message": "hi"}},
        },
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_job_finished"
    )
    handler_mock = mocker.patch.object(
        background_jobs,
        "HANDLERS",
        {ktp_controller.background_jobs.BackgroundJobType.NOOP: mocker.AsyncMock()},
    )

    async def get_is_idle():
        return True

    job = background_jobs.BackgroundJobExecutionTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await job._BackgroundJobExecutionTask__run_due_jobs()

    get_due_mock.assert_awaited_once_with(is_idle=True)
    mark_running_mock.assert_awaited_once_with("uuid-1")
    handler_mock[
        ktp_controller.background_jobs.BackgroundJobType.NOOP
    ].assert_awaited_once()
    mark_finished_mock.assert_awaited_once_with(
        "uuid-1", ktp_controller.background_jobs.BackgroundJobState.SUCCEEDED
    )


@pytest.mark.anyio
async def test_run_due_jobs_reports_failure_when_handler_raises(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_jobs",
        return_value=[{"uuid": "uuid-2", "job": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_background_job_running",
        return_value={"uuid": "uuid-2", "job": {"type": "noop"}},
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_job_finished"
    )

    async def failing_handler(payload):
        raise RuntimeError("boom")

    mocker.patch.object(
        background_jobs,
        "HANDLERS",
        {ktp_controller.background_jobs.BackgroundJobType.NOOP: failing_handler},
    )

    async def get_is_idle():
        return False

    job = background_jobs.BackgroundJobExecutionTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )
    await job._BackgroundJobExecutionTask__run_due_jobs()

    mark_finished_mock.assert_awaited_once_with(
        "uuid-2",
        ktp_controller.background_jobs.BackgroundJobState.FAILED,
        last_error="boom",
    )


@pytest.mark.anyio
async def test_run_due_jobs_skips_unknown_job_type_without_raising(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_jobs",
        return_value=[{"uuid": "uuid-3", "job": {"type": "not_a_real_type"}}],
    )
    mark_running_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_job_running"
    )

    async def get_is_idle():
        return True

    job = background_jobs.BackgroundJobExecutionTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise, and must not even try to mark the job running
    # since there is nothing registered to run it.
    await job._BackgroundJobExecutionTask__run_due_jobs()

    mark_running_mock.assert_not_called()


@pytest.mark.anyio
async def test_run_due_jobs_skips_job_when_mark_running_fails(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_due_background_jobs",
        return_value=[{"uuid": "uuid-4", "job": {"type": "noop"}}],
    )
    mocker.patch(
        "ktp_controller.api.client.mark_background_job_running",
        side_effect=RuntimeError("api down"),
    )
    mark_finished_mock = mocker.patch(
        "ktp_controller.api.client.mark_background_job_finished"
    )

    async def get_is_idle():
        return True

    job = background_jobs.BackgroundJobExecutionTask(
        interval_sec=9999, get_is_idle=get_is_idle
    )

    # Must not raise even though mark_background_job_running failed.
    await job._BackgroundJobExecutionTask__run_due_jobs()

    mark_finished_mock.assert_not_called()


@pytest.mark.anyio
async def test_install_abitti2_handler_installs_requested_version(mocker):
    install_mock = mocker.patch("ktp_controller.agent.abitti2_install.install")
    handler = background_jobs.HANDLERS[
        ktp_controller.background_jobs.BackgroundJobType.INSTALL_ABITTI2
    ]

    await handler(
        ktp_controller.background_jobs.InstallAbitti2JobArgs(version="1.42.0")
    )

    install_mock.assert_awaited_once_with("v1.42.0")


def _make_task(**kwargs):
    async def get_is_idle():
        return True

    return background_jobs.BackgroundJobExecutionTask(
        interval_sec=9999, get_is_idle=get_is_idle, **kwargs
    )


def _mock_jobs(mocker, *job_types):
    jobs = [
        {"uuid": f"uuid-{index}", "job": {"type": job_type}}
        for index, job_type in enumerate(job_types)
    ]
    mocker.patch("ktp_controller.api.client.get_due_background_jobs", return_value=jobs)
    return mocker.patch(
        "ktp_controller.api.client.mark_background_job_running",
        side_effect=lambda job_uuid: next(j for j in jobs if j["uuid"] == job_uuid),
    )


@pytest.mark.anyio
@pytest.mark.parametrize("handler_error", [None, RuntimeError("boom")])
async def test_is_running_job_only_while_running_a_job(mocker, handler_error):
    _mock_jobs(mocker, "noop")
    mocker.patch("ktp_controller.api.client.mark_background_job_finished")
    changes = []
    task = _make_task(
        on_running_job_change=lambda: changes.append(task.is_running_job())
    )

    async def handler(args):
        assert task.is_running_job() is True
        changes.append("handler")
        if handler_error is not None:
            raise handler_error

    mocker.patch.object(
        background_jobs,
        "HANDLERS",
        {ktp_controller.background_jobs.BackgroundJobType.NOOP: handler},
    )

    assert task.is_running_job() is False
    await task._BackgroundJobExecutionTask__run_due_jobs()

    assert task.is_running_job() is False
    assert changes == [True, "handler", False]


@pytest.mark.anyio
async def test_is_running_job_is_cleared_when_reporting_the_result_fails(mocker):
    _mock_jobs(mocker, "noop")
    mocker.patch(
        "ktp_controller.api.client.mark_background_job_finished",
        side_effect=RuntimeError("api down"),
    )
    task = _make_task()

    with pytest.raises(RuntimeError, match="api down"):
        await task._BackgroundJobExecutionTask__run_due_jobs()

    assert task.is_running_job() is False


@pytest.mark.anyio
async def test_run_due_jobs_runs_only_one_job_per_poll(mocker):
    mark_running_mock = _mock_jobs(mocker, "noop", "noop")
    mocker.patch("ktp_controller.api.client.mark_background_job_finished")

    await _make_task()._BackgroundJobExecutionTask__run_due_jobs()

    mark_running_mock.assert_awaited_once_with("uuid-0")


@pytest.mark.anyio
async def test_run_due_jobs_is_not_blocked_by_an_unknown_job(mocker):
    mark_running_mock = _mock_jobs(mocker, "not_a_real_type", "noop")
    mocker.patch("ktp_controller.api.client.mark_background_job_finished")

    await _make_task()._BackgroundJobExecutionTask__run_due_jobs()

    mark_running_mock.assert_awaited_once_with("uuid-1")


@pytest.mark.anyio
async def test_run_due_jobs_leaves_job_pending_when_lock_is_taken(mocker):
    mark_running_mock = _mock_jobs(mocker, "noop")
    task = _make_task()

    with ktp_controller.agent.job_lock.try_acquire():
        await task._BackgroundJobExecutionTask__run_due_jobs()

    mark_running_mock.assert_not_called()
    assert task.is_running_job() is False


@pytest.mark.anyio
async def test_run_due_jobs_holds_lock_while_running_a_job(mocker):
    _mock_jobs(mocker, "noop")
    mocker.patch("ktp_controller.api.client.mark_background_job_finished")
    locked_in_handler = []

    async def handler(args):
        with ktp_controller.agent.job_lock.try_acquire() as is_locked:
            locked_in_handler.append(not is_locked)

    mocker.patch.object(
        background_jobs,
        "HANDLERS",
        {ktp_controller.background_jobs.BackgroundJobType.NOOP: handler},
    )

    await _make_task()._BackgroundJobExecutionTask__run_due_jobs()

    assert locked_in_handler == [True]
