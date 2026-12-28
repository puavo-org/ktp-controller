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


JOB_UUID = "5f0c6a52-8f0e-4d0a-9b43-3f4a0f7c2a11"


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


@pytest.mark.parametrize(("argv", "expected_limit"), [([], 100), (["--limit", "5"], 5)])
def test_run_event_log(mocker, capsys, argv, expected_limit):
    import websockets

    mocker.patch.object(websockets, "connect")
    post_mock = mocker.patch(
        "ktp_controller.api.client._post",
        return_value=[{"uuid": JOB_UUID, "type": "command_sent"}],
    )
    mocker.patch("sys.argv", ["ktp-controller-cli", "event_log", *argv])

    assert ktp_controller.cli.main.run() == 0

    post_mock.assert_awaited_once_with(
        "/api/v1/event/list_events", json={"limit": expected_limit}
    )
    assert "type: command_sent" in capsys.readouterr().out


@pytest.mark.parametrize("limit", ["0", "1001", "many"])
def test_run_event_log_rejects_bad_limit(mocker, limit):
    mocker.patch("sys.argv", ["ktp-controller-cli", "event_log", "--limit", limit])

    with pytest.raises(SystemExit):
        ktp_controller.cli.main.run()
