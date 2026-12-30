import asyncio
import contextlib
import datetime
import uuid

import pytest

import ktp_controller.abitti2.client
import ktp_controller.agent.abitti2_install as abitti2_install
import ktp_controller.agent.main as agent_main
import ktp_controller.agent.state
import ktp_controller.agent.tasks.base
import ktp_controller.api.client
import ktp_controller.messages

_T0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
_SAMPLE_REPORT: dict = {"v": 5, "created_at": _T0}


def _is_idle(**overrides):
    kwargs = {
        "utcnow": _T0,
        "started_at": _T0 - datetime.timedelta(hours=1),
        "last_status_report": _SAMPLE_REPORT,
        "is_auto_control_enabled": True,
        "has_locked_exam_packages": False,
        "has_unarchived_answers": False,
        "next_exam_package_scheduled_lock_time": _T0 + datetime.timedelta(hours=9),
        "is_running_background_job": False,
        "has_unfinished_abitti2_install": False,
    }
    kwargs.update(overrides)
    return agent_main._compute_is_idle(**kwargs)


def test_idle_when_all_conditions_are_met():
    assert _is_idle() is True


def test_not_idle_without_started_at():
    assert _is_idle(started_at=None) is False


def test_not_idle_when_started_less_than_30min_ago():
    assert (
        _is_idle(started_at=_T0 - datetime.timedelta(minutes=29, seconds=59)) is False
    )


def test_idle_when_started_at_least_30min_ago():
    assert _is_idle(started_at=_T0 - datetime.timedelta(minutes=30)) is True


def test_not_idle_while_running_a_background_job():
    assert _is_idle(is_running_background_job=True) is False


def test_not_idle_with_an_unfinished_abitti2_install():
    assert _is_idle(has_unfinished_abitti2_install=True) is False


def test_not_idle_without_last_status_report():
    assert _is_idle(last_status_report=None) is False


def test_idle_when_last_status_report_is_just_under_30secs_old():
    assert (
        _is_idle(
            last_status_report={
                **_SAMPLE_REPORT,
                "created_at": _T0 - datetime.timedelta(seconds=29, milliseconds=999),
            }
        )
        is True
    )


def test_not_idle_when_last_status_report_is_exactly_30secs_old():
    assert (
        _is_idle(
            last_status_report={
                **_SAMPLE_REPORT,
                "created_at": _T0 - datetime.timedelta(seconds=30),
            }
        )
        is False
    )


def test_not_idle_when_last_status_report_is_more_than_30secs_old():
    assert (
        _is_idle(
            last_status_report={
                **_SAMPLE_REPORT,
                "created_at": _T0 - datetime.timedelta(seconds=31),
            }
        )
        is False
    )


def test_not_idle_when_auto_control_is_disabled():
    assert _is_idle(is_auto_control_enabled=False) is False


def test_not_idle_with_locked_exam_packages():
    assert _is_idle(has_locked_exam_packages=True) is False


def test_not_idle_with_unarchived_answers():
    assert _is_idle(has_unarchived_answers=True) is False


def test_idle_when_there_is_no_next_exam_package():
    assert _is_idle(next_exam_package_scheduled_lock_time=None) is True


def test_not_idle_when_next_lock_time_is_within_8h():
    assert (
        _is_idle(
            next_exam_package_scheduled_lock_time=_T0 + datetime.timedelta(hours=1)
        )
        is False
    )


def test_not_idle_when_next_lock_time_is_exactly_8h_away():
    assert (
        _is_idle(
            next_exam_package_scheduled_lock_time=_T0 + datetime.timedelta(hours=8)
        )
        is False
    )


def test_idle_when_next_lock_time_is_more_than_8h_away():
    assert (
        _is_idle(
            next_exam_package_scheduled_lock_time=_T0
            + datetime.timedelta(hours=8, seconds=1)
        )
        is True
    )


def _should_cleanup(**overrides):
    kwargs = {
        "state": "running",
        "no_active_students": True,
        "was_no_active_students": False,
    }
    kwargs.update(overrides)
    return agent_main._should_cleanup_rotated_logs(**kwargs)


def test_should_cleanup_on_zero_edge_while_running():
    assert _should_cleanup(state="running") is True


def test_should_cleanup_on_zero_edge_while_stopping():
    assert _should_cleanup(state="stopping") is True


def test_should_not_cleanup_when_already_was_no_active_students():
    assert _should_cleanup(was_no_active_students=True) is False


def test_should_not_cleanup_when_students_are_still_active():
    assert _should_cleanup(no_active_students=False) is False


def test_should_not_cleanup_in_other_states():
    for state in (None, "ready", "stopped", "archived"):
        assert _should_cleanup(state=state) is False


def test_should_download_final_answers_with_active_students():
    assert agent_main._should_download_answers(is_final=True, no_active_students=False)


def test_should_download_final_answers_without_active_students():
    assert agent_main._should_download_answers(is_final=True, no_active_students=True)


def test_should_download_nonfinal_answers_with_active_students():
    assert agent_main._should_download_answers(is_final=False, no_active_students=False)


def test_should_not_download_nonfinal_answers_without_active_students():
    assert not agent_main._should_download_answers(
        is_final=False, no_active_students=True
    )


async def _run_simple_command(handler):
    command = ktp_controller.messages.Command.CREATE_STATUS_REPORT
    command_uuid = uuid.uuid4()
    result = await agent_main._run_command(
        {command: handler},
        command_uuid,
        ktp_controller.messages.SimpleCommandData(command=command),
    )
    assert result.command_uuid == command_uuid
    return result.command_status, result.error_message


@pytest.mark.anyio
@pytest.mark.parametrize(
    "command_status",
    [
        ktp_controller.messages.CommandStatus.OK,
        ktp_controller.messages.CommandStatus.OK_NO_CHANGE,
    ],
)
async def test_run_command_reports_status_of_handler(command_status):
    async def handler(command_data):
        return command_status

    assert await _run_simple_command(handler) == (command_status, None)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "exception", [agent_main._CommandError("boom"), RuntimeError("boom")]
)
async def test_run_command_reports_error_when_handler_raises(exception):
    async def handler(command_data):
        raise exception

    assert await _run_simple_command(handler) == (
        ktp_controller.messages.CommandStatus.ERROR,
        "boom",
    )


class FakeWebsocket:
    """A connection which stays silent until closed."""

    def __init__(self):
        self.closed = asyncio.Event()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    def __aiter__(self):
        return self

    async def __anext__(self):
        await self.closed.wait()
        raise StopAsyncIteration

    async def close(self):
        self.closed.set()


@pytest.fixture
def installation(mocker):
    """Entering the returned context manager makes an Abitti2
    installation to be in progress."""
    # Events cannot be shared between the event loops of different tests.
    finished = asyncio.Event()
    finished.set()
    mocker.patch.object(abitti2_install, "_STARTED", asyncio.Event())
    mocker.patch.object(abitti2_install, "_FINISHED", finished)
    return abitti2_install._in_progress()


@pytest.fixture
def agent():
    return agent_main.Agent(
        state=ktp_controller.agent.state.AgentState(),
        approx_reconnect_timeout_sec=0,
    )


def _mock_exam_packages(mocker, *, current=None, next_packages=()):
    mocker.patch.object(
        ktp_controller.api.client, "get_current_exam_package", return_value=current
    )
    mocker.patch.object(
        ktp_controller.api.client,
        "get_next_exam_packages",
        return_value=list(next_packages),
    )


def _api_exam_package(**overrides):
    """An exam package as the API gives it."""
    package = {
        "external_id": str(uuid.uuid4()),
        "start_time": "2030-01-01T12:00:00.000+0000",
        "end_time": "2030-01-01T13:00:00.000+0000",
        "lock_time": "2030-01-01T11:00:00.000+0000",
        "locked": False,
        "state": None,
        "state_changed_at": None,
        "started_at": None,
        "archived_at": None,
    }
    package.update(overrides)
    if "start_time" in overrides:
        package["lock_time"] = None
    return package


async def _settle():
    for _ in range(50):
        await asyncio.sleep(0)


@pytest.mark.anyio
async def test_no_abitti2_connection_during_installation(agent, installation, mocker):
    websockets = []

    def connect(url, **kwargs):
        websockets.append(FakeWebsocket())
        return websockets[-1]

    mocker.patch.object(agent_main.websockets, "connect", connect)
    mocker.patch.object(ktp_controller.abitti2.client, "get_abitti2_websock_url")
    mocker.patch.object(ktp_controller.abitti2.client, "get_basic_auth")
    shutdown = asyncio.Event()
    mocker.patch.object(agent_main, "_SHUTDOWN_EVENT", shutdown)
    mocker.patch.object(ktp_controller.agent.tasks.base, "SHUTDOWN_EVENT", shutdown)

    with installation:
        task = asyncio.create_task(
            agent._Agent__maintain_websocket_connection_to_abitti2()
        )
        await _settle()
        assert websockets == []

    await _settle()
    assert len(websockets) == 1
    assert not websockets[0].closed.is_set()

    # An installation closes the connection, and no new one is opened.
    abitti2_install._FINISHED.clear()
    abitti2_install._STARTED.set()
    await _settle()
    assert len(websockets) == 1
    assert websockets[0].closed.is_set()

    abitti2_install._STARTED.clear()
    abitti2_install._FINISHED.set()
    await _settle()
    assert len(websockets) == 2

    shutdown.set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.anyio
async def test_no_abitti2_version_fetch_during_installation(
    agent, installation, mocker
):
    get_version = mocker.patch.object(
        ktp_controller.abitti2.client, "get_current_abitti2_version"
    )
    _mock_exam_packages(mocker)

    with installation:
        inputs = await agent._Agent__build_status_report_inputs()

    get_version.assert_not_called()
    assert inputs.abitti2_version is None
    assert "failed to get current Abitti2 version" not in inputs.warnings


@pytest.mark.parametrize(
    ("is_pending", "is_installing", "is_reported"),
    [(False, False, False), (True, False, True), (True, True, False)],
)
@pytest.mark.anyio
async def test_status_report_tells_about_pending_abitti2_recovery(
    agent, installation, mocker, is_pending, is_installing, is_reported
):
    mocker.patch.object(abitti2_install, "is_pending", return_value=is_pending)
    mocker.patch.object(ktp_controller.abitti2.client, "get_current_abitti2_version")
    _mock_exam_packages(mocker)

    with installation if is_installing else contextlib.nullcontext():
        inputs = await agent._Agent__build_status_report_inputs()

    assert any("waiting to be recovered" in e for e in inputs.errors) is is_reported


@pytest.mark.parametrize("has_current", [False, True])
@pytest.mark.anyio
async def test_status_report_lists_the_next_exam_packages(agent, mocker, has_current):
    mocker.patch.object(ktp_controller.abitti2.client, "get_current_abitti2_version")
    current = _api_exam_package(locked=True) if has_current else None
    unlocked = _api_exam_package(lock_time=None)
    _mock_exam_packages(mocker, current=current, next_packages=[unlocked])

    inputs = await agent._Agent__build_status_report_inputs()

    if has_current:
        assert inputs.current_exam_package["uuid"] == current["external_id"]
    else:
        assert inputs.current_exam_package is None
    (next_package,) = inputs.next_exam_packages
    assert next_package["uuid"] == unlocked["external_id"]
    assert next_package["locked"] is False
    assert next_package["scheduled_lock_time"] is None


@pytest.mark.anyio
async def test_status_report_tells_about_failing_exam_package_query(agent, mocker):
    mocker.patch.object(ktp_controller.abitti2.client, "get_current_abitti2_version")
    _mock_exam_packages(mocker)
    mocker.patch.object(
        ktp_controller.api.client,
        "get_next_exam_packages",
        side_effect=RuntimeError("no API"),
    )

    inputs = await agent._Agent__build_status_report_inputs()

    assert inputs.next_exam_packages is None
    assert "failed to get exam packages" in inputs.errors


@pytest.mark.anyio
async def test_no_timed_exam_package_work_during_installation(
    agent, installation, mocker
):
    get_current = mocker.patch.object(
        ktp_controller.api.client, "get_current_exam_package"
    )

    with installation:
        changed = await agent._Agent__work_on_current_exam_package(
            trigger=agent_main.Trigger.TIME
        )

    assert changed is False
    get_current.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize(("hours_until_lock", "is_idle"), [(9, True), (7, False)])
# Without a lock time the start time counts.
@pytest.mark.parametrize("time_field", ["lock_time", "start_time"])
async def test_is_idle_with_an_upcoming_exam_package(
    agent, mocker, time_field, hours_until_lock, is_idle
):
    utcnow = datetime.datetime.now(datetime.UTC)
    lock_time = utcnow + datetime.timedelta(hours=hours_until_lock)
    # The API gives times as strings.
    _mock_exam_packages(
        mocker,
        next_packages=[_api_exam_package(**{time_field: lock_time.isoformat()})],
    )
    mocker.patch.object(
        agent_main.ktp_controller.agent.files,
        "get_cached_files",
        return_value={"answers": []},
    )
    mocker.patch.object(
        agent._Agent__status_report_task,
        "get_last_report",
        return_value={"created_at": utcnow},
    )
    agent._Agent__started_at = utcnow - datetime.timedelta(hours=1)
    agent._Agent__is_auto_control_enabled = True

    assert await agent.is_idle() is is_idle
