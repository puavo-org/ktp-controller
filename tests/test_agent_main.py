import datetime

import ktp_controller.agent.main as agent_main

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


# _compute_report_is_idle


def test_report_is_idle_when_idle_and_no_errors():
    assert agent_main._compute_report_is_idle(is_idle=True, errors=[]) is True


def test_report_not_idle_when_not_idle_and_no_errors():
    assert agent_main._compute_report_is_idle(is_idle=False, errors=[]) is False


def test_report_not_idle_when_idle_but_errors_present():
    assert (
        agent_main._compute_report_is_idle(
            is_idle=True, errors=["failed to get locked exam packages"]
        )
        is False
    )
