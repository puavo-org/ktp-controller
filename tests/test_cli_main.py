import argparse
import asyncio
import uuid

import pytest

import ktp_controller.cli.main
import ktp_controller.messages
import ktp_controller.schemas


def _status_report_message(make_v5_status_report, **kwargs) -> str:
    status_report_dict = make_v5_status_report(**kwargs)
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


@pytest.mark.anyio
async def test_wait_for_fresh_status_report_returns_matching_report(
    make_v5_status_report,
):
    ui_websock = _FakeUIWebsocket(
        [_status_report_message(make_v5_status_report, is_idle=True)]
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
    make_v5_status_report,
):
    pong_message = ktp_controller.messages.PongMessage(
        data=ktp_controller.messages.PongData(ping_uuid=uuid.uuid4())
    ).model_dump_json()
    ui_websock = _FakeUIWebsocket(
        [
            pong_message,
            _status_report_message(make_v5_status_report, is_idle=False),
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


@pytest.mark.parametrize("is_prod_mode", [False, True])
def test_run_offers_crash_agent_only_outside_prod_mode(mocker, capsys, is_prod_mode):
    mocker.patch("ktp_controller.cli.main.is_prod_mode", return_value=is_prod_mode)
    run_command_mock = mocker.patch(
        "ktp_controller.cli.main.run_command", return_value=0
    )

    mocker.patch("sys.argv", ["ktp-controller-cli", "--help"])
    with pytest.raises(SystemExit):
        ktp_controller.cli.main.run()
    assert ("crash_agent" in capsys.readouterr().out) is not is_prod_mode

    mocker.patch("sys.argv", ["ktp-controller-cli", "crash_agent"])
    if is_prod_mode:
        with pytest.raises(SystemExit):
            ktp_controller.cli.main.run()
        assert "invalid choice: 'crash_agent'" in capsys.readouterr().err
        run_command_mock.assert_not_called()
    else:
        assert ktp_controller.cli.main.run() == 0
        run_command_mock.assert_called_once()
