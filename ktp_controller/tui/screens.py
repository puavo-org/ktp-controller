# Standard library imports
import asyncio
import datetime
import json
import typing

# Third-party imports
import httpx2
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Log, Static

# Internal imports
import ktp_controller.api.client
import ktp_controller.background_jobs

__all__ = [
    "EventScreen",
    "MainScreen",
]


_POLL_INTERVAL_SEC = 2.0

# How long a finished background job stays on the list.
_FINISHED_JOB_VISIBILITY = datetime.timedelta(minutes=2)

# The most the API returns at once.
_EVENT_LIMIT = 1000


def _localtimestr(value: str) -> str:
    return (
        datetime.datetime.fromisoformat(value)
        .astimezone()
        .strftime("%Y-%m-%d %H:%M:%S")
    )


def _error_detail(api_error: httpx2.HTTPError) -> str:
    if isinstance(api_error, httpx2.HTTPStatusError):
        try:
            return str(api_error.response.json()["detail"])
        except (ValueError, KeyError):
            pass
    return str(api_error)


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


def _is_listed_job(job: dict[str, typing.Any], now: datetime.datetime) -> bool:
    if job["finished_at"] is None:
        return True
    finished_at = datetime.datetime.fromisoformat(job["finished_at"])
    return now - finished_at < _FINISHED_JOB_VISIBILITY


def _format_job(job: dict[str, typing.Any]) -> str:
    args = " ".join(f"{name}={value!r}" for name, value in job["job"]["args"].items())

    times = []
    not_before = ktp_controller.background_jobs.get_not_before(
        ktp_controller.background_jobs.WhenAdapter.validate_python(job["when"])
    )
    for title, value in (
        ("created", job["dbrow_created_at"]),
        ("not before", None if not_before is None else not_before.isoformat()),
        ("started", job["started_at"]),
        ("finished", job["finished_at"]),
    ):
        times.append(f"{title}: {'-' if value is None else _localtimestr(value)}")

    lines = [
        f"{job['job']['type']} [{job['state']}] {args}",
        "  ".join(times[:2]),
        "  ".join(times[2:]),
    ]
    if job["last_error"] is not None:
        lines.append(f"error: {job['last_error']}")

    return "\n".join(lines)


def _is_cancellable(job: dict[str, typing.Any]) -> bool:
    # The API cancels only pending jobs.
    return bool(
        job["state"] == ktp_controller.background_jobs.BackgroundJobState.PENDING
    )


class _JobRow(Horizontal):
    DEFAULT_CSS = """
    _JobRow {
      height: auto;
      border-bottom: solid $panel;
    }

    _JobRow Static {
      width: 1fr;
    }
    """

    def __init__(self, job: dict[str, typing.Any]) -> None:
        super().__init__()
        self.job_uuid: str = job["uuid"]
        self.__job = job

    def compose(self) -> ComposeResult:
        yield Static(_format_job(self.__job), markup=False)
        yield Button(
            "Cancel", variant="warning", disabled=not _is_cancellable(self.__job)
        )

    def show(self, job: dict[str, typing.Any]) -> None:
        self.__job = job
        # Not composed yet right after mounting.
        for text in self.query(Static):
            text.update(_format_job(job))
        for button in self.query(Button):
            button.disabled = not _is_cancellable(job)


class MainScreen(_PollingScreen):
    """Actions, and the background jobs which are active or have just
    finished.
    """

    def __init__(self) -> None:
        super().__init__()
        self.__rows: dict[str, _JobRow] = {}

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(classes="api-error", markup=False)
        yield Static("Background jobs")
        yield VerticalScroll(id="jobs")
        yield Footer()

    async def refresh_data(self) -> None:
        now = datetime.datetime.now(datetime.UTC)
        jobs = {
            job["uuid"]: job
            for job in await ktp_controller.api.client.list_background_jobs()
            if _is_listed_job(job, now)
        }

        for job_uuid in set(self.__rows) - set(jobs):
            await self.__rows.pop(job_uuid).remove()

        # Rows are updated in place, to keep the focus where it is.
        for job_uuid, job in jobs.items():
            if job_uuid in self.__rows:
                self.__rows[job_uuid].show(job)
            else:
                self.__rows[job_uuid] = _JobRow(job)
                await self.query_one("#jobs").mount(self.__rows[job_uuid])

    @on(Button.Pressed, "_JobRow Button")
    async def cancel_job(self, event: Button.Pressed) -> None:
        row = event.button.parent
        assert isinstance(row, _JobRow)
        try:
            await ktp_controller.api.client.cancel_background_job(row.job_uuid)
        except httpx2.HTTPError as api_error:
            self.notify(
                f"Cancelling failed: {_error_detail(api_error)}",
                severity="error",
                markup=False,
            )
        self.poll_now()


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
