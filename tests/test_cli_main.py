import argparse
import asyncio
import uuid

import pytest

import ktp_controller.cli.main
import ktp_controller.messages
import ktp_controller.schemas


def _status_report_message(make_v4_status_report, **kwargs) -> str:
    status_report_dict = make_v4_status_report(**kwargs)
    status_report_dict.pop("reported_at")
    status_report = ktp_controller.schemas.StatusReport.model_validate(
        status_report_dict
    )
    message = ktp_controller.messages.StatusReportMessage(
        data=ktp_controller.messages.StatusReportData(status_report=status_report)
    )
    return message.model_dump_json()


class _FakeUIWebsocket:
    """Fake async iterable mimicking an open websockets.connect() result."""

    def __init__(self, messages: list[str]):
        self._messages = messages

    def __aiter__(self):
        return self._generate()

    async def _generate(self):
        for message in self._messages:
            yield message


class _FakeHangingUIWebsocket:
    """Fake async iterable that never yields, for timeout tests."""

    def __aiter__(self):
        return self._generate()

    async def _generate(self):
        await asyncio.sleep(3600)
        yield "unreachable"


TASK_UUID = "5f0c6a52-8f0e-4d0a-9b43-3f4a0f7c2a11"


@pytest.mark.anyio
async def test_wait_for_fresh_status_report_returns_matching_report(
    make_v4_status_report,
):
    ui_websock = _FakeUIWebsocket(
        [_status_report_message(make_v4_status_report, is_idle=True)]
    )

    result = await ktp_controller.cli.main._wait_for_fresh_status_report(
        ui_websock, 1.0
    )

    assert result is not None
    assert result["errors"] == []
    assert result["ktp_controller"]["is_idle"] is True
    assert result["reported_at"] is None


@pytest.mark.anyio
async def test_wait_for_fresh_status_report_skips_other_message_kinds(
    make_v4_status_report,
):
    pong_message = ktp_controller.messages.PongMessage(
        data=ktp_controller.messages.PongData(ping_uuid=uuid.uuid4())
    ).model_dump_json()
    ui_websock = _FakeUIWebsocket(
        [
            pong_message,
            _status_report_message(make_v4_status_report, is_idle=False),
        ]
    )

    result = await ktp_controller.cli.main._wait_for_fresh_status_report(
        ui_websock, 1.0
    )

    assert result is not None
    assert result["ktp_controller"]["is_idle"] is False


@pytest.mark.anyio
async def test_wait_for_fresh_status_report_returns_none_on_timeout():
    ui_websock = _FakeHangingUIWebsocket()

    result = await ktp_controller.cli.main._wait_for_fresh_status_report(
        ui_websock, 0.05
    )

    assert result is None


@pytest.mark.anyio
async def test_dispatch_command_rescue_never_opens_ui_websocket(mocker):
    import websockets

    connect_mock = mocker.patch.object(websockets, "connect")
    run_mock = mocker.patch("ktp_controller.cli.rescue.run", return_value=None)

    result = await ktp_controller.cli.main._dispatch_command(
        argparse.Namespace(COMMAND="rescue")
    )

    assert result == 0
    connect_mock.assert_not_called()
    run_mock.assert_awaited_once()


@pytest.mark.parametrize(
    ("argv", "expected_message", "expected_not_before"),
    [
        (["noop"], "", None),
        (
            ["noop", "--message", "hello", "--not-before", "2030-01-31T18:00+02:00"],
            "hello",
            "2030-01-31T16:00:00.000+0000",
        ),
    ],
)
def test_run_create_scheduled_task(
    mocker, capsys, argv, expected_message, expected_not_before
):
    import websockets

    mocker.patch.object(websockets, "connect")
    mocker.patch("ktp_controller.os.get_login_user", return_value="alice")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post", return_value={"uuid": TASK_UUID}
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "create_scheduled_task", *argv])

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop", "message": expected_message},
            "trigger": {"kind": "when_idle", "not_before": expected_not_before},
            "created_by": "alice",
        },
    )
    assert capsys.readouterr().out.strip() == f"uuid: {TASK_UUID}"


@pytest.mark.parametrize("not_before", ["tomorrow", "2030-01-31T18:00"])
def test_run_create_scheduled_task_rejects_bad_not_before(mocker, not_before):
    mocker.patch(
        "sys.argv",
        [
            "ktp-controller-cli",
            "create_scheduled_task",
            "noop",
            "--not-before",
            not_before,
        ],
    )

    with pytest.raises(SystemExit):
        ktp_controller.cli.main.run()


def test_run_create_install_abitti2_scheduled_task(mocker):
    import websockets

    mocker.patch.object(websockets, "connect")
    mocker.patch("ktp_controller.os.get_login_user", return_value="alice")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post", return_value={"uuid": TASK_UUID}
    )
    mocker.patch(
        "sys.argv",
        [
            "ktp-controller-cli",
            "create_scheduled_task",
            "install-abitti2",
            "--version",
            "1.42.0",
        ],
    )

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "install-abitti2", "version": "v1.42.0"},
            "trigger": {"kind": "when_idle", "not_before": None},
            "created_by": "alice",
        },
    )


@pytest.mark.parametrize("version_args", [[], ["--version", "newest"]])
def test_run_create_install_abitti2_scheduled_task_rejects_bad_version(
    mocker, version_args
):
    mocker.patch(
        "sys.argv",
        [
            "ktp-controller-cli",
            "create_scheduled_task",
            "install-abitti2",
            *version_args,
        ],
    )

    with pytest.raises(SystemExit):
        ktp_controller.cli.main.run()


def test_run_create_scheduled_task_reports_already_active_task(mocker):
    import httpx2
    import websockets

    mocker.patch.object(websockets, "connect")
    mocker.patch("ktp_controller.os.get_login_user", return_value="alice")
    response = httpx2.Response(409, json={"detail": "already pending"})
    mocker.patch(
        "ktp_controller.api.client._post",
        side_effect=httpx2.HTTPStatusError(
            "conflict",
            request=httpx2.Request("POST", "http://localhost"),
            response=response,
        ),
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "create_scheduled_task", "noop"])

    with pytest.raises(SystemExit, match="create_scheduled_task failed: already"):
        ktp_controller.cli.main.run()


def test_run_cancel_scheduled_task(mocker, capsys):
    import websockets

    mocker.patch.object(websockets, "connect")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post", return_value={"uuid": TASK_UUID}
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "cancel_scheduled_task", TASK_UUID])

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/scheduled_task/cancel_task", json={"uuid": TASK_UUID}
    )
    assert capsys.readouterr().out.strip() == f"uuid: {TASK_UUID}"


@pytest.mark.parametrize("status_code", [404, 409])
def test_run_cancel_scheduled_task_reports_refusal(mocker, status_code):
    import httpx2
    import websockets

    mocker.patch.object(websockets, "connect")
    mocker.patch(
        "ktp_controller.api.client._post",
        side_effect=httpx2.HTTPStatusError(
            "refused",
            request=httpx2.Request("POST", "http://localhost"),
            response=httpx2.Response(status_code, json={"detail": "no can do"}),
        ),
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "cancel_scheduled_task", TASK_UUID])

    with pytest.raises(SystemExit, match="cancel_scheduled_task failed: no can do"):
        ktp_controller.cli.main.run()


@pytest.mark.parametrize(
    ("argv", "expected_state"), [([], None), (["--state", "failed"], "failed")]
)
def test_run_list_scheduled_tasks(mocker, capsys, argv, expected_state):
    import websockets

    mocker.patch.object(websockets, "connect")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post",
        return_value=[{"uuid": TASK_UUID, "last_error": "boom"}],
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "list_scheduled_tasks", *argv])

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/scheduled_task/list_tasks", json={"state": expected_state}
    )
    out = capsys.readouterr().out
    assert f"uuid: {TASK_UUID}" in out
    assert "last_error: boom" in out


@pytest.mark.parametrize(("argv", "expected_limit"), [([], 100), (["--limit", "5"], 5)])
def test_run_event_log(mocker, capsys, argv, expected_limit):
    import websockets

    mocker.patch.object(websockets, "connect")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post",
        return_value=[{"uuid": TASK_UUID, "type": "command_sent"}],
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "event-log", *argv])

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/event/list_events", json={"limit": expected_limit}
    )
    assert "type: command_sent" in capsys.readouterr().out


@pytest.mark.parametrize("limit", ["0", "1001", "many"])
def test_run_event_log_rejects_bad_limit(mocker, limit):
    mocker.patch("sys.argv", ["ktp-controller-cli", "event-log", "--limit", limit])

    with pytest.raises(SystemExit):
        ktp_controller.cli.main.run()
