import datetime
import uuid

import pytest

import ktp_controller.agent.main as agent_main
import ktp_controller.messages

_T0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
_SAMPLE_REPORT: dict = {"v": 4, "created_at": _T0}


def _is_idle(**overrides):
    kwargs = {
        "utcnow": _T0,
        "started_at": _T0 - datetime.timedelta(hours=1),
        "last_status_report": _SAMPLE_REPORT,
        "is_auto_control_enabled": True,
        "has_locked_exam_packages": False,
        "has_unarchived_answers": False,
        "next_exam_package_scheduled_lock_time": _T0 + datetime.timedelta(hours=9),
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


async def _run_check_tasks_command(handler):
    command = ktp_controller.messages.Command.CHECK_TASKS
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

    assert await _run_check_tasks_command(handler) == (command_status, None)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "exception", [agent_main._CommandError("boom"), RuntimeError("boom")]
)
async def test_run_command_reports_error_when_handler_raises(exception):
    async def handler(command_data):
        raise exception

    assert await _run_check_tasks_command(handler) == (
        ktp_controller.messages.CommandStatus.ERROR,
        "boom",
    )
