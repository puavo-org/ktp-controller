# Standard library imports
import asyncio
import datetime
import json
import typing

# Third-party imports
import httpx2
from textual.app import ComposeResult
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import Footer, Header, Log, Static

# Internal imports
import ktp_controller.api.client

__all__ = [
    "EventScreen",
    "MainScreen",
]


_POLL_INTERVAL_SEC = 2.0

# The most the API returns at once.
_EVENT_LIMIT = 1000


def _localtimestr(value: str) -> str:
    return (
        datetime.datetime.fromisoformat(value)
        .astimezone()
        .strftime("%Y-%m-%d %H:%M:%S")
    )


class _PollingScreen(Screen[None]):
    """A screen which keeps its content up to date by polling the API,
    for as long as it is the visible one.
    """

    DEFAULT_CSS = """
    .api-error {
      color: $error;
      height: auto;
    }
    """

    async def refresh_data(self) -> None:
        raise NotImplementedError

    def poll_now(self) -> None:
        """Refreshes the content without waiting for the next round."""
        self.run_worker(self.__poll, group="poll", exclusive=True)

    def on_mount(self) -> None:
        self.poll_now()

    def on_screen_resume(self) -> None:
        # The first resume can come before the widgets are there, then
        # on_mount() starts polling.
        if self.is_mounted:
            self.poll_now()

    def on_screen_suspend(self) -> None:
        self.workers.cancel_group(self, "poll")

    async def __refresh(self) -> None:
        error = ""
        try:
            await self.refresh_data()
        except (httpx2.HTTPError, ValueError) as api_error:
            error = f"API unreachable: {api_error}"
        api_error_widget = self.query_one(".api-error", Static)
        api_error_widget.update(error)
        api_error_widget.display = bool(error)

    async def __poll(self) -> typing.NoReturn:
        while True:
            try:
                await self.__refresh()
            except NoMatches:
                # The widgets are removed before this worker is
                # cancelled when the app is closing.
                pass
            await asyncio.sleep(_POLL_INTERVAL_SEC)


class MainScreen(Screen[None]):
    def compose(self) -> ComposeResult:
        yield Header()
        yield Footer()


def _format_event(event: dict[str, typing.Any]) -> str:
    return (
        f"{_localtimestr(event['dbrow_created_at'])}  {event['type']}  "
        f"{json.dumps(event['data'], ensure_ascii=False)}"
    )


class EventScreen(_PollingScreen):
    """The event log, oldest first. It follows new events when scrolled
    to the bottom, and otherwise stays where the reader left it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.__shown_uuids: set[str] = set()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(classes="api-error", markup=False)
        yield Log()
        yield Footer()

    async def refresh_data(self) -> None:
        events = await ktp_controller.api.client.list_events(limit=_EVENT_LIMIT)

        lines = []
        # The API lists the newest events first.
        for event in reversed(events):
            if event["uuid"] not in self.__shown_uuids:
                self.__shown_uuids.add(event["uuid"])
                lines.append(_format_event(event))

        if lines:
            log = self.query_one(Log)
            log.write_lines(lines, scroll_end=log.is_vertical_scroll_end)
