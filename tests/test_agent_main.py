import datetime

import pytest

import ktp_controller.agent.main as agent_main
import ktp_controller.agent.state
import ktp_controller.api.client
import ktp_controller.files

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


@pytest.fixture
def agent():
    return agent_main.Agent(
        state=ktp_controller.agent.state.AgentState(),
        approx_reconnect_timeout_sec=0,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(("hours_until_lock", "is_idle"), [(9, True), (7, False)])
async def test_is_idle_with_an_upcoming_exam_package(
    agent, mocker, hours_until_lock, is_idle
):
    utcnow = datetime.datetime.now(datetime.UTC)
    lock_time = utcnow + datetime.timedelta(hours=hours_until_lock)
    mocker.patch.object(
        ktp_controller.api.client, "get_locked_exam_packages", return_value=[]
    )
    # The API gives times as strings.
    mocker.patch.object(
        ktp_controller.api.client,
        "get_upcoming_exam_packages",
        return_value=[{"lock_time": lock_time.isoformat()}],
    )
    mocker.patch.object(
        agent_main.ktp_controller.files,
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
