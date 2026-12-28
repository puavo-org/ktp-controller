"""The websocket connection to the API, and what has been learned of
it and over it.
"""

# Standard library imports
import asyncio
import dataclasses
import logging
import typing

# Third-party imports
import websockets

# Internal imports
import ktp_controller.api.client
import ktp_controller.messages
import ktp_controller.utils

__all__ = [
    "ApiState",
    "listen",
]

_LOGGER = logging.getLogger(__name__)


_MAX_RECONNECT_DELAY_SEC = 8


@dataclasses.dataclass
class ApiState:
    """The latest knowledge of the API."""

    # None until the first attempt to connect has ended.
    is_connected: bool | None = None
    status_report: dict[str, typing.Any] | None = None
    upcoming_exam_packages: list[dict[str, typing.Any]] = dataclasses.field(
        default_factory=list
    )
    # Why the latest query of the status failed, empty if it did not.
    status_error: str = ""


def _get_status_report(data: str | bytes) -> dict[str, typing.Any] | None:
    """The status report of a message, or None if the message is about
    something else.
    """
    message_dict = ktp_controller.utils.json_loads_dict(data)
    if message_dict.get("kind") != ktp_controller.messages.MessageKind.STATUS_REPORT:
        return None
    message = ktp_controller.messages.StatusReportMessage.model_validate(message_dict)
    return message.data.status_report.model_dump(mode="json")


async def listen(
    *,
    on_connected: typing.Callable[[], None],
    on_status_report: typing.Callable[[dict[str, typing.Any]], None],
    on_disconnected: typing.Callable[[], None],
) -> typing.NoReturn:
    """Stays connected to the ui_websocket of the API, reconnecting
    with exponential backoff. on_disconnected is called also when a
    connection attempt fails.
    """
    reconnect_delay = 1

    while True:
        try:
            async with websockets.connect(
                ktp_controller.api.client.get_ui_websock_url()
            ) as websock:
                reconnect_delay = 1
                on_connected()
                async for data in websock:
                    status_report = _get_status_report(data)
                    if status_report is not None:
                        on_status_report(status_report)
        except (OSError, ValueError, websockets.WebSocketException) as error:
            _LOGGER.warning("Lost connection to the API: %s", error)

        on_disconnected()
        await asyncio.sleep(reconnect_delay)
        reconnect_delay = min(reconnect_delay * 2, _MAX_RECONNECT_DELAY_SEC)
