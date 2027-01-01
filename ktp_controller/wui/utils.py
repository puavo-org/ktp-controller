# Standard library imports
import asyncio
import logging
import typing

# Third-party imports
import fastapi
import websockets

# Internal imports
import ktp_controller.api.client
import ktp_controller.messages
import ktp_controller.utils

__all__ = [
    "BrowserSocketRegistry",
    "raw_abitti2_stats_message_listener",
]

_LOGGER = logging.getLogger(__name__)


class BrowserSocketRegistry:
    """Tracks browser WebSocket connections and notifies them of new data.

    Deliberately minimal: unlike ktp_controller.api.utils.PubSubBroadcaster,
    there is exactly one kind of event to fan out, so no channel/pubsub
    abstraction is needed here.

    Browsers are also told whether the server is reachable, i.e. whether
    WUI is connected to the API and Agent is connected to it. Nothing is
    told before that is known, which is only right after WUI has started.
    """

    def __init__(self) -> None:
        self.__websocks: set[fastapi.WebSocket] = set()
        self.__is_server_reachable: bool | None = None

    async def register(self, websock: fastapi.WebSocket) -> None:
        self.__websocks.add(websock)
        # The page may have been loaded between two changes.
        if self.__is_server_reachable is not None:
            await self.__send(websock, self.__server_state_text())

    async def unregister(self, websock: fastapi.WebSocket) -> None:
        self.__websocks.discard(websock)

    async def notify_all(self) -> None:
        await self.__send_all("abitti2_stats_changed")

    async def set_server_reachable(self, is_server_reachable: bool) -> None:
        """Tells browsers, if this is news."""
        if is_server_reachable == self.__is_server_reachable:
            return
        self.__is_server_reachable = is_server_reachable
        await self.__send_all(self.__server_state_text())

    def __server_state_text(self) -> str:
        return (
            "server_reachable" if self.__is_server_reachable else "server_unreachable"
        )

    async def __send_all(self, text: str) -> None:
        for websock in self.__websocks.copy():
            await self.__send(websock, text)

    async def __send(self, websock: fastapi.WebSocket, text: str) -> None:
        try:
            await websock.send_text(text)
        except Exception as e:
            _LOGGER.error(
                "Failed to notify browser websocket %r, closing it: %s",
                websock,
                e,
            )
            try:
                await websock.close(code=1000)
            except Exception as e:
                _LOGGER.error(
                    "Could not close browser websocket %r properly "
                    "(perhaps the connection was already broken): %s",
                    websock,
                    e,
                )


_NOTIFY_ON_MESSAGE_KINDS = frozenset(
    {
        # Emitted by the API right after it saves a message into the
        # Redis-backed RAW_ABITTI2_STATS_MESSAGES list that WUI uses
        # for the student list view.
        ktp_controller.messages.MessageKind.ABITTI2_STATS_CHANGED,
        # Emitted whenever the agent saves a new status report, which
        # is also the only place the current student access code is
        # available (it isn't part of the raw stats messages above).
        ktp_controller.messages.MessageKind.STATUS_REPORT,
    }
)


async def raw_abitti2_stats_message_listener(registry: BrowserSocketRegistry) -> None:
    """Maintains a persistent connection to the API's ui_websocket and
    notifies `registry` whenever UI may need a refresh: on any message
    kind in _NOTIFY_ON_MESSAGE_KINDS. Also keeps `registry` informed of
    whether the server is reachable.

    Reconnects with exponential backoff on disconnect, mirroring
    ktp_controller.tui.connection.listen.

    """
    reconnect_delay = 1
    max_reconnect_delay = 8

    while True:
        try:
            async with websockets.connect(
                ktp_controller.api.client.get_ui_websock_url()
            ) as websock:
                reconnect_delay = 1
                async for data in websock:
                    msg_dict = ktp_controller.utils.json_loads_dict(data)
                    kind = msg_dict.get("kind")
                    if kind == ktp_controller.messages.MessageKind.AGENT_CONNECTION:
                        message = ktp_controller.messages.AgentConnectionMessage
                        await registry.set_server_reachable(
                            message.model_validate(msg_dict).data.is_connected
                        )
                    elif kind in _NOTIFY_ON_MESSAGE_KINDS:
                        await registry.notify_all()
        except Exception as e:
            _LOGGER.warning("Lost connection to API ui_websocket: %s", e)

        await registry.set_server_reachable(False)
        await asyncio.sleep(reconnect_delay)
        reconnect_delay = min(reconnect_delay * 2, max_reconnect_delay)


def extract_filter(
    key: typing.Any, container: typing.Mapping[typing.Any, typing.Any]
) -> typing.Any:
    return container[key]
