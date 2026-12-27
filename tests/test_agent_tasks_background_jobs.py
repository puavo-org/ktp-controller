import pytest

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
