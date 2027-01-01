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
    "CommandResults",
    "listen",
]

_LOGGER = logging.getLogger(__name__)


_MAX_RECONNECT_DELAY_SEC = 8

# How many results of commands which nobody is waiting for are kept.
_MAX_UNCLAIMED_RESULTS = 32

_CommandResult = ktp_controller.messages.CommandResultData


class CommandResults:
    """Hands the results of commands to those who sent them. A result
    can arrive before the reply which tells the UUID of its command, so
    also results nobody waits for are kept for a while. Results of
    commands sent by others arrive too.
    """

    def __init__(self) -> None:
        # In the order of arrival.
        self.__futures: dict[str, asyncio.Future[_CommandResult]] = {}
        self.__is_closed = False

    def __future(self, command_uuid: str) -> asyncio.Future[_CommandResult]:
        if command_uuid not in self.__futures:
            loop = asyncio.get_running_loop()
            self.__futures[command_uuid] = loop.create_future()
        return self.__futures[command_uuid]

    def add(self, result: _CommandResult) -> None:
        future = self.__future(str(result.command_uuid))
        if not future.done():
            future.set_result(result)
        unclaimed = [uuid for uuid, other in self.__futures.items() if other.done()]
        for command_uuid in unclaimed[:-_MAX_UNCLAIMED_RESULTS]:
            del self.__futures[command_uuid]

    async def wait(self, command_uuid: str) -> _CommandResult:
        """The result of a command. Cancelled if no result can arrive
        anymore.
        """
        if self.__is_closed:
            raise asyncio.CancelledError
        try:
            return await self.__future(command_uuid)
        finally:
            self.__futures.pop(command_uuid, None)

    def close(self) -> None:
        """No more results are going to arrive."""
        self.__is_closed = True
        for future in self.__futures.values():
            future.cancel()


@dataclasses.dataclass
class ApiState:
    """The latest knowledge of the API."""

    # None until the first attempt to connect has ended.
    is_connected: bool | None = None
    # Whether Agent is connected to the API, None until told.
    is_agent_connected: bool | None = None
    status_report: dict[str, typing.Any] | None = None
    command_results: CommandResults = dataclasses.field(default_factory=CommandResults)
    # A command for the current exam package has no result yet.
    is_exam_package_command_pending: bool = False


def _parse_message(
    data: str | bytes,
) -> (
    ktp_controller.messages.StatusReportMessage
    | ktp_controller.messages.CommandResultMessage
    | ktp_controller.messages.AgentConnectionMessage
    | None
):
    """None if the message is of no interest."""
    message_dict = ktp_controller.utils.json_loads_dict(data)
    kind = message_dict.get("kind")
    if kind == ktp_controller.messages.MessageKind.STATUS_REPORT:
        return ktp_controller.messages.StatusReportMessage.model_validate(message_dict)
    if kind == ktp_controller.messages.MessageKind.COMMAND_RESULT:
        return ktp_controller.messages.CommandResultMessage.model_validate(message_dict)
    if kind == ktp_controller.messages.MessageKind.AGENT_CONNECTION:
        return ktp_controller.messages.AgentConnectionMessage.model_validate(
            message_dict
        )
    return None


async def listen(
    *,
    on_connected: typing.Callable[[], None],
    on_status_report: typing.Callable[[dict[str, typing.Any]], None],
    on_command_result: typing.Callable[[_CommandResult], None],
    on_agent_connection: typing.Callable[[bool], None],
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
                    message = _parse_message(data)
                    if isinstance(message, ktp_controller.messages.StatusReportMessage):
                        on_status_report(
                            message.data.status_report.model_dump(mode="json")
                        )
                    elif isinstance(
                        message, ktp_controller.messages.AgentConnectionMessage
                    ):
                        on_agent_connection(message.data.is_connected)
                    elif message is not None:
                        on_command_result(message.data)
        except (OSError, ValueError, websockets.WebSocketException) as error:
            _LOGGER.warning("Lost connection to the API: %s", error)

        on_disconnected()
        await asyncio.sleep(reconnect_delay)
        reconnect_delay = min(reconnect_delay * 2, _MAX_RECONNECT_DELAY_SEC)
