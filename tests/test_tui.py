# Standard library imports
import asyncio
import datetime
import logging
import re
import typing
import uuid

# Third-party imports
import httpx2
import pytest
import textual.color
import textual.events
import textual.selection
import websockets
from textual.containers import VerticalScroll
from textual.widgets import (
    Button,
    Collapsible,
    Footer,
    Input,
    Log,
    MaskedInput,
    Select,
    Static,
)
from textual.widgets._collapsible import CollapsibleTitle
from textual.widgets._footer import FooterKey

# Internal imports
import ktp_controller.api.client
import ktp_controller.examomatic.mock.client
import ktp_controller.messages
import ktp_controller.schemas
import ktp_controller.tui.connection
import ktp_controller.tui.main
import ktp_controller.tui.screens as screens
import ktp_controller.tui.status
import ktp_controller.tui.terminal
from ktp_controller import VERSION, WORKDIR


def _job(uuid, state, *, finished_ago=None):
    now = datetime.datetime.now(datetime.UTC)
    return {
        "uuid": uuid,
        "dbrow_created_at": now.isoformat(),
        "job": {"type": "noop", "args": {"message": "[not markup]"}},
        "when": [{"idle": True}],
        "state": state,
        "state_changed_at": now.isoformat(),
        "started_at": None,
        "finished_at": (
            None
            if finished_ago is None
            else (now - datetime.timedelta(seconds=finished_ago)).isoformat()
        ),
        "last_error": None,
    }


def _http_error(status_code, detail):
    request = httpx2.Request("POST", "http://api.invalid")
    return httpx2.HTTPStatusError(
        detail,
        request=request,
        response=httpx2.Response(status_code, json={"detail": detail}, request=request),
    )


def _from_now(**delta):
    return (
        datetime.datetime.now(datetime.UTC) + datetime.timedelta(**delta)
    ).isoformat()


def _next_exam_package(*, start_time, end_time, locked):
    """An exam package as it is listed in a status report."""
    return {
        "uuid": str(uuid.uuid4()),
        "state": None,
        "state_changed_at": None,
        "started_at": None,
        "archived_at": None,
        "scheduled_lock_time": None,
        "scheduled_start_time": start_time,
        "scheduled_end_time": end_time,
        "locked": locked,
    }


@pytest.fixture
def make_report(make_v5_status_report):
    """A status report which has something on every card."""

    def _make(
        *,
        started_ago=3 * 3600,
        free_bytes=100 * 1024**3,
        cert_expires_in_days=100,
        exam_package=None,
        next_exam_packages=(),
    ):
        current_exam_package = None
        if exam_package is not None:
            current_exam_package = {
                "uuid": str(uuid.uuid4()),
                "state_changed_at": None,
                "archived_at": None,
                "scheduled_lock_time": _from_now(),
                "locked": True,
                **exam_package,
            }
        report = make_v5_status_report(
            created_at=_from_now(),
            domain="some-name.koe.abitti.net",
            abitti2_version="1.42.0",
            is_auto_control_enabled=True,
            current_exam_package=current_exam_package,
            next_exam_packages=[
                _next_exam_package(**package) for package in next_exam_packages
            ],
        )
        report["ktp_controller"]["started_at"] = _from_now(seconds=-started_ago)
        report["ktp_controller"]["settings"]["hostname"] = "[not markup]"
        report["abitti2"]["cert"] = {
            "domains": ["some-name.koe.abitti.net"],
            "expires_at": _from_now(days=cert_expires_in_days, hours=1),
        }
        report["os"].update(
            puavo_os_image_release="Indium", puavo_os_image_name="indium.img"
        )
        report["os"]["stats"].update(
            disk_usage=[
                {
                    "dirpath": WORKDIR,
                    "total": 200 * 1024**3,
                    "used": 100 * 1024**3,
                    "free": free_bytes,
                }
            ],
            uptime=9 * 86400 + 60,
        )
        return report

    return _make


def _status_report_message(report_dict):
    report_dict = dict(report_dict)
    report_dict.pop("reported_at", None)
    report = ktp_controller.schemas.StatusReport.model_validate(report_dict)
    return ktp_controller.messages.StatusReportMessage(
        data=ktp_controller.messages.StatusReportData(status_report=report)
    )


class _FakeUiWebsocket:
    """The ui_websocket of the API, served for real."""

    def __init__(self, get_report):
        self.__get_report = get_report
        self.is_down = False
        self.connections: set[websockets.ServerConnection] = set()

    def process_request(self, connection, _request):
        if self.is_down:
            return connection.respond(503, "down")
        return None

    async def handle(self, connection):
        self.connections.add(connection)
        try:
            # The API asks the agent for a report when a client connects.
            report = self.__get_report()
            if report is not None:
                message = _status_report_message(report)
                await connection.send(message.model_dump_json())
            await connection.wait_closed()
        finally:
            self.connections.discard(connection)

    async def send(self, message):
        for connection in list(self.connections):
            await connection.send(message.model_dump_json())

    async def send_agent_connection(self, is_connected):
        await self.send(
            ktp_controller.messages.AgentConnectionMessage(
                data=ktp_controller.messages.AgentConnectionData(
                    is_connected=is_connected
                )
            )
        )

    async def send_status_report(self, report_dict):
        report_dict = dict(report_dict)
        # The default domain of the reports of the tests is not one the
        # status cards accept.
        report_dict["abitti2"] = dict(
            report_dict["abitti2"], domain="some-name.koe.abitti.net"
        )
        await self.send(_status_report_message(report_dict))

    async def go_down(self):
        self.is_down = True
        for connection in list(self.connections):
            await connection.close(code=1012)

    def come_back(self):
        self.is_down = False


class _FakeApi:
    def __init__(self):
        self.websocket = _FakeUiWebsocket(lambda: self.report)
        self.jobs: list[dict] = []
        # Newest first, like the API lists them.
        self.events: list[dict] = []
        self.requests: list[tuple[str, dict]] = []
        self.errors: dict[str, Exception] = {}
        # Replies to requests which otherwise get an empty one.
        self.replies: dict[str, typing.Any] = {}
        self.report: dict | None = None

    def add_events(self, count):
        for _ in range(count):
            number = len(self.events)
            self.events.insert(
                0,
                {
                    "uuid": str(number),
                    "dbrow_created_at": "2030-01-31T16:00:00.000+0000",
                    "type": "command_sent",
                    "data": {"number": number},
                },
            )

    async def post(self, path, **kwargs):
        action = path.rsplit("/", 1)[-1]
        if action in self.errors:
            raise self.errors[action]
        if action == "list_jobs":
            return list(self.jobs)
        if action == "list_events":
            return list(self.events)
        self.requests.append((action, kwargs["json"]))
        return self.replies.get(action, {})


@pytest.fixture
async def api(mocker):
    fake_api = _FakeApi()
    mocker.patch.object(ktp_controller.api.client, "_post", fake_api.post)
    # Shorter than for real, for the tests of the polling screens. The
    # shorter it is, the slower the tests are: the pilot waits for the
    # app to be idle.
    mocker.patch.object(screens, "_REFRESH_INTERVAL_SEC", 1)
    mocker.patch.object(ktp_controller.tui.connection, "_MAX_RECONNECT_DELAY_SEC", 0.1)
    async with websockets.serve(
        fake_api.websocket.handle,
        "127.0.0.1",
        0,
        process_request=fake_api.websocket.process_request,
    ) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        mocker.patch.object(
            ktp_controller.api.client,
            "get_ui_websock_url",
            return_value=f"ws://127.0.0.1:{port}",
        )
        yield fake_api


async def _wait_until(pilot, condition):
    async with asyncio.timeout(10):
        while not condition():
            await pilot.pause(0.02)


async def _wait_until_connected(pilot):
    await _wait_until(pilot, lambda: pilot.app.api_state.is_connected)


def _job_rows(app):
    return {row.job_uuid: row for row in app.screen.query(screens._JobRow)}


def _text(widget):
    return str(widget.render())


@pytest.mark.anyio
async def test_keys_switch_screens_and_quit(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        assert isinstance(app.screen, screens.MainScreen)
        await pilot.press("e")
        assert isinstance(app.screen, screens.EventScreen)
        await pilot.press("j")
        assert isinstance(app.screen, screens.JobsScreen)
        await pilot.press("m")
        assert isinstance(app.screen, screens.MainScreen)
        await pilot.press("q")

    assert app.return_code == 0
    assert app.return_value is None


@pytest.mark.anyio
async def test_footer_lists_global_shortcuts_first(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:

        def footer_keys():
            return [key.key for key in app.screen.query(FooterKey)]

        await _wait_until(pilot, lambda: footer_keys() == ["q", "m", "e", "j"])


@pytest.mark.anyio
@pytest.mark.parametrize("key", ["m", "e", "j"])
async def test_footer_shows_the_local_time_at_its_right_end(api, key):
    def seconds_of_day(value):
        return value.hour * 3600 + value.minute * 60 + value.second

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press(key)
        await _wait_until(pilot, lambda: app.screen.query(screens._Clock))
        await pilot.pause()

        clock = app.screen.query_one(screens._Clock)
        footer = app.screen.query_one(Footer)
        assert clock.region.right == footer.region.right
        assert clock.region.y == footer.region.y
        shown = datetime.datetime.strptime(_text(clock), "%H:%M:%S")
        age = seconds_of_day(datetime.datetime.now()) - seconds_of_day(shown)
        # Modulo, in case midnight has just passed.
        assert age % (24 * 3600) < 10


@pytest.mark.anyio
async def test_footer_clock_is_updated(api, mocker):
    mocker.patch.object(screens, "_CLOCK_INTERVAL_SEC", 0.5)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        # The footer replaces its clock when the bindings change, so
        # each clock is compared only with itself.
        first_texts: dict = {}

        def is_updated():
            return any(
                _text(clock) != first_texts.setdefault(clock, _text(clock))
                for clock in app.screen.query(screens._Clock)
                if _text(clock)
            )

        await _wait_until(pilot, is_updated)


@pytest.mark.parametrize(
    ("now", "shown", "delay"),
    [
        # A late tick makes up for the missed time.
        ("15:23:06.000", "15:23:06", 4.0),
        ("15:23:05.000", "15:23:05", 5.0),
        ("15:23:14.700", "15:23:14", 0.3),
        # Too close to the next tick, which is therefore skipped.
        ("15:23:14.800", "15:23:15", 5.2),
        ("15:23:59.999", "15:24:00", 5.001),
    ],
)
def test_clock_ticks_at_multiples_of_five_seconds(now, shown, delay):
    time, seconds_to_next_tick = screens._clock_tick(
        datetime.datetime.fromisoformat(f"2026-12-30T{now}+02:00")
    )

    assert time.strftime("%H:%M:%S") == shown
    assert seconds_to_next_tick == pytest.approx(delay, abs=1e-5)


@pytest.mark.anyio
async def test_screens_cannot_be_switched_while_a_modal_is_open(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until_connected(pilot)
        await pilot.click("#create-job-action")
        await pilot.press("e")

        assert isinstance(app.screen, screens.CreateJobScreen)


@pytest.mark.anyio
async def test_finished_jobs_disappear_after_a_day(api):
    api.jobs = [
        _job("pending", "pending"),
        _job("recent", "succeeded", finished_ago=23 * 3600),
        _job("old", "succeeded", finished_ago=25 * 3600),
    ]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until(pilot, lambda: _job_rows(app))

        assert list(_job_rows(app)) == ["pending", "recent"]
        row = _job_rows(app)["pending"]
        assert "noop [pending] pending" in _text(row.query_one(CollapsibleTitle))
        assert _text(row.query_one(".job-details")).splitlines()[0] == (
            '{"job": {"type": "noop", "args": {"message": "[not markup]"}}, '
            '"when": [{"idle": true}]}'
        )

        api.jobs = [_job("recent", "succeeded", finished_ago=25 * 3600)]
        await _wait_until(pilot, lambda: not _job_rows(app))


@pytest.mark.anyio
async def test_job_list_follows_only_when_scrolled_to_the_bottom(api):
    api.jobs = [_job(str(number), "pending") for number in range(20)]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        jobs_view = app.screen.query_one("#jobs", VerticalScroll)

        async def add_job_and_wait():
            job_count = len(api.jobs) + 1
            api.jobs = [*api.jobs, _job(str(job_count), "pending")]
            await _wait_until(pilot, lambda: len(_job_rows(app)) == job_count)
            await pilot.pause(0.2)

        await _wait_until(pilot, lambda: len(_job_rows(app)) == 20)
        await add_job_and_wait()
        assert jobs_view.max_scroll_y > 0
        assert jobs_view.scroll_y == jobs_view.max_scroll_y

        jobs_view.focus()
        await pilot.press("pageup")
        await pilot.pause(0.5)
        position = jobs_view.scroll_y
        assert position < jobs_view.max_scroll_y
        await add_job_and_wait()
        assert jobs_view.scroll_y == position

        await pilot.press("end")
        await pilot.pause(0.5)
        await add_job_and_wait()
        assert jobs_view.scroll_y == jobs_view.max_scroll_y


@pytest.mark.anyio
async def test_short_job_list_starts_at_the_top(api):
    api.jobs = [_job("a", "pending")]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until(pilot, lambda: _job_rows(app))
        await pilot.pause(0.2)
        jobs_view = app.screen.query_one("#jobs", VerticalScroll)

        assert jobs_view.scroll_y == 0
        assert _job_rows(app)["a"].region.y == jobs_view.region.y


@pytest.mark.anyio
async def test_job_details_are_shown_only_when_expanded(api):
    api.jobs = [_job("a", "pending")]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until(pilot, lambda: _job_rows(app))
        row = _job_rows(app)["a"]
        details = row.query_one(".job-details")
        assert row.query_one(Collapsible).collapsed
        assert not details.region

        # The title can be clicked only once it has been laid out.
        await _wait_until(pilot, lambda: row.query_one(CollapsibleTitle).region)
        await pilot.pause(0.2)
        await pilot.click(row.query_one(CollapsibleTitle))
        await _wait_until(pilot, lambda: details.region)

        # Stays expanded, and is kept up to date.
        api.jobs = [_job("a", "running")]
        await _wait_until(
            pilot, lambda: "[running]" in _text(row.query_one(CollapsibleTitle))
        )
        assert not row.query_one(Collapsible).collapsed

        row.query_one(CollapsibleTitle).focus()
        await pilot.press("enter")
        await _wait_until(pilot, lambda: not details.region)


@pytest.mark.anyio
async def test_only_pending_jobs_can_be_cancelled(api):
    api.jobs = [_job("a", "pending"), _job("b", "running")]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until(pilot, lambda: len(_job_rows(app)) == 2)
        buttons = {uuid: row.query_one(Button) for uuid, row in _job_rows(app).items()}

        assert buttons["a"].visible
        assert not buttons["a"].disabled
        assert not buttons["b"].visible
        assert buttons["b"].disabled

        buttons["a"].press()
        await _wait_until(pilot, lambda: api.requests)

        assert api.requests == [("cancel_job", {"uuid": "a"})]

        # The row is updated, not replaced.
        api.jobs = [_job("a", "running"), _job("b", "running")]
        await _wait_until(pilot, lambda: buttons["a"].disabled)
        assert not buttons["a"].visible


@pytest.mark.anyio
async def test_api_errors_are_shown(api):
    api.errors["list_jobs"] = httpx2.ConnectError("connection refused")

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(notifications=True) as pilot:
        await pilot.press("j")
        api_error = app.screen.query_one(".api-error", Static)
        await _wait_until(pilot, lambda: "unreachable" in _text(api_error))

        del api.errors["list_jobs"]
        api.jobs = [_job("a", "pending")]
        await _wait_until(pilot, lambda: _job_rows(app) and not api_error.display)

        api.errors["cancel_job"] = _http_error(409, "job is not pending")
        _job_rows(app)["a"].query_one(Button).press()
        await _wait_until(pilot, lambda: app._notifications)

        assert [n.message for n in app._notifications] == [
            "Cancelling failed: job is not pending"
        ]


@pytest.mark.anyio
async def test_job_view_is_cleared_while_the_api_fails(api):
    api.jobs = [_job("a", "pending")]

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        create = app.screen.query_one("#create-job-action", Button)
        await _wait_until(pilot, lambda: _job_rows(app))
        assert not create.disabled

        api.errors["list_jobs"] = httpx2.ConnectError("connection refused")
        await _wait_until(pilot, lambda: not _job_rows(app))
        assert create.disabled

        del api.errors["list_jobs"]
        # The rows come back a moment before the button is enabled.
        await _wait_until(pilot, lambda: _job_rows(app) and not create.disabled)


@pytest.mark.anyio
async def test_create_job_form(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until_connected(pilot)
        await pilot.click("#create-job-action")
        assert isinstance(app.focused, Select)
        app.screen.query_one("#job-type", Select).value = "install-abitti2"
        await pilot.pause()
        version = app.screen.query_one("#job-version", MaskedInput)
        assert not version.display

        app.screen.query_one("#create", Button).press()
        await pilot.pause()
        error = app.screen.query_one("#create-job-error", Static)
        assert "Choose" in _text(error)

        app.screen.query_one("#job-version-kind", Select).value = "specific"
        await pilot.pause()
        assert version.display

        # Validated while typing.
        version.focus()
        await pilot.press("1", ".")
        await pilot.pause()
        assert "Version must be" in _text(error)
        assert version.has_class("-invalid")

        await pilot.press(*"42.0")
        await pilot.pause()
        assert _text(error) == ""
        assert version.has_class("-valid")

        app.screen.query_one("#job-not-before", MaskedInput).value = "2030-13-31 18:00"
        app.screen.query_one("#create", Button).press()
        await pilot.pause()
        assert "Not before" in _text(error)

        app.screen.query_one("#job-not-before", MaskedInput).value = "2030-01-31 18:00"
        app.screen.query_one("#create", Button).press()
        await _wait_until(pilot, lambda: api.requests)

    # The form takes the local time of the host.
    not_before = datetime.datetime(2030, 1, 31, 18).astimezone(datetime.UTC)
    assert api.requests == [
        (
            "create_job",
            {
                "job": {"type": "install-abitti2", "args": {"version": "v1.42.0"}},
                "when": [
                    {"idle": True},
                    "AND",
                    {"not_before": not_before.strftime("%Y-%m-%dT%H:%M:%S.000+0000")},
                ],
            },
        )
    ]


@pytest.mark.anyio
async def test_event_log_follows_only_when_scrolled_to_the_bottom(api):
    api.add_events(100)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("e")
        log = app.screen.query_one(Log)

        async def add_events_and_wait():
            line_count = log.line_count
            api.add_events(5)
            await _wait_until(pilot, lambda: log.line_count == line_count + 5)
            await pilot.pause(0.2)

        await _wait_until(pilot, lambda: log.line_count == 100)
        await add_events_and_wait()
        assert log.scroll_y == log.max_scroll_y
        assert '{"number": 104}' in log.lines[-1]

        log.focus()
        await pilot.press("pageup")
        await pilot.pause(0.5)
        position = log.scroll_y
        assert position < log.max_scroll_y
        await add_events_and_wait()
        assert log.scroll_y == position

        await pilot.press("end")
        await pilot.pause(0.5)
        await add_events_and_wait()
        assert log.scroll_y == log.max_scroll_y


def test_run_restores_the_log_handlers(mocker):
    mocker.patch.object(ktp_controller.tui.main.KtpTuiApp, "run")
    mocker.patch.object(ktp_controller.tui.terminal, "is_background_light")
    handlers = logging.getLogger().handlers

    assert ktp_controller.tui.main.run() == 0

    assert logging.getLogger().handlers is handlers


def _theme_of_run(mocker, *, is_background_light):
    mocker.patch.object(
        ktp_controller.tui.terminal,
        "is_background_light",
        return_value=is_background_light,
    )
    themes = []
    mocker.patch.object(
        ktp_controller.tui.main.KtpTuiApp,
        "run",
        autospec=True,
        side_effect=lambda app: themes.append(app.theme),
    )
    ktp_controller.tui.main.run()
    return themes[0]


@pytest.mark.parametrize(
    ("is_background_light", "theme"),
    [(True, "textual-light"), (False, "textual-dark"), (None, "textual-dark")],
)
def test_run_chooses_the_theme_by_the_terminal(
    mocker, monkeypatch, is_background_light, theme
):
    monkeypatch.delenv("TEXTUAL_THEME", raising=False)

    assert _theme_of_run(mocker, is_background_light=is_background_light) == theme


def test_run_leaves_the_theme_to_the_environment_variable(mocker, monkeypatch):
    monkeypatch.setenv("TEXTUAL_THEME", "nord")

    # Textual reads the variable when it is imported, so it has no
    # effect here.
    assert _theme_of_run(mocker, is_background_light=True) == "textual-dark"
    ktp_controller.tui.terminal.is_background_light.assert_not_called()


@pytest.mark.anyio
async def test_choosing_a_specific_version_focuses_its_field(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until_connected(pilot)
        await pilot.click("#create-job-action")
        app.screen.query_one("#job-version-kind", Select).focus()
        # Opens the list and picks "Specific version", the second one.
        await pilot.press("enter", "down", "down", "enter")
        await pilot.pause()

        assert app.focused is app.screen.query_one("#job-version", MaskedInput)


@pytest.mark.anyio
async def test_create_job_form_installs_the_latest_version(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until_connected(pilot)
        await pilot.click("#create-job-action")
        app.screen.query_one("#job-type", Select).value = "install-abitti2"
        app.screen.query_one("#job-version-kind", Select).value = "latest"
        await pilot.pause()
        app.screen.query_one("#create", Button).press()
        await _wait_until(pilot, lambda: api.requests)

    assert api.requests[0][1]["job"]["args"] == {"version": "latest"}


def _card_title(app, card_id):
    return _text(app.screen.query_one(f"#{card_id} .frame-title", Static))


def _card_lines(app, card_id):
    """The rows of a card, each as a line."""
    card = app.screen.query_one(f"#{card_id}")
    unavailable = card.query_one(".card-unavailable", Static)
    if unavailable.display:
        return [_text(unavailable)]
    lines = []
    for row in card.query("_RowView"):
        texts = [row.query_one(".row-label", Static)]
        texts += [
            text
            for text in row.query(".row-values Static").results(Static)
            if text.display and text.parent.display
        ]
        lines.append(" ".join(_text(text) for text in texts))
    return lines


def _switch_texts(app):
    """Switches every text which can be, as clicking them would."""
    for text in app.screen.query(ktp_controller.tui.status._SwitchText):
        text.action_switch()


def _local(value):
    return ktp_controller.tui.status.format_time(datetime.datetime.fromisoformat(value))


_CARD_IDS = (
    "controller-info",
    "abitti2-info",
    "host-info",
    "current-exam-package",
    "next-exam-package",
)


@pytest.mark.anyio
async def test_status_cards_show_the_status_report(api, make_report):
    api.report = make_report(
        exam_package={
            "state": "running",
            "scheduled_start_time": _from_now(hours=-1),
            "scheduled_end_time": _from_now(hours=2, minutes=30),
            "started_at": _from_now(minutes=-55, seconds=-10),
        },
        next_exam_packages=[
            {
                "start_time": _from_now(days=3, hours=1),
                "end_time": _from_now(days=3, hours=4),
                "locked": True,
            }
        ],
    )

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, "host-info") != ["Not available yet."]
        )

        report = api.report["ktp_controller"]
        exam_package = report["current_exam_package"]
        next_package = report["next_exam_packages"][0]
        assert _card_lines(app, "controller-info") == [
            f"Version: {VERSION}",
            f"Started at: {_local(report['started_at'])}",
            "Auto control: On",
            "Idle: No",
        ]
        assert _card_lines(app, "abitti2-info") == [
            "Version: 1.42.0",
            "Name: some-name",
            f"Certificate expires: {_local(api.report['abitti2']['cert']['expires_at'])}",
        ]
        host_lines = _card_lines(app, "host-info")
        assert host_lines[:2] == [
            "Version: Indium",
            "Name: [not markup]",
        ]
        assert host_lines[3] == "Free disk space: Plenty"
        assert _card_lines(app, "current-exam-package") == [
            "State: Running",
            # No lateness once started.
            f"Scheduled start time: {_local(exam_package['scheduled_start_time'])}",
            f"Started at: {_local(exam_package['started_at'])}",
            f"Scheduled end time: {_local(exam_package['scheduled_end_time'])}",
        ]
        assert _card_lines(app, "next-exam-package") == [
            f"Scheduled start time: {_local(next_package['scheduled_start_time'])}",
            f"Scheduled end time: {_local(next_package['scheduled_end_time'])}",
            "Locked: Yes",
        ]
        for card_id in _CARD_IDS:
            assert "⚠" not in _card_title(app, card_id)

        _switch_texts(app)
        await pilot.pause()

        assert _card_lines(app, "controller-info")[1] == "Started at: 3 hours ago"
        host_lines = _card_lines(app, "host-info")
        assert host_lines[0] == "Version: indium.img"
        assert host_lines[2] == "Started at: 9 days ago"
        assert _card_lines(app, "current-exam-package")[1:] == [
            # Has no other text once started.
            f"Scheduled start time: {_local(exam_package['scheduled_start_time'])}",
            "Started at: 55 minutes ago",
            "Scheduled end time: in 2 hours",
        ]
        assert _card_lines(app, "next-exam-package")[:2] == [
            "Scheduled start time: in 3 days",
            "Scheduled end time: in 3 days",
        ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("card_id", "selector", "expected"),
    [
        ("abitti2-info", ".row-label", "Version:"),
        ("abitti2-info", ".row-value", "1.42.0"),
        ("controller-info", "#auto-control-value", "On"),
        ("host-info", ".row-value", "Indium"),
    ],
)
async def test_double_click_selects_one_label_or_value(
    api, make_report, card_id, selector, expected
):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, card_id) != ["Not available yet."]
        )
        await pilot.pause()

        text = app.screen.query(f"#{card_id} {selector}").first()
        await pilot.double_click(text)

        assert app.screen.get_selected_text() == expected


@pytest.mark.anyio
async def test_double_click_beside_a_value_selects_nothing(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, "host-info") != ["Not available yet."]
        )
        await pilot.pause()

        row = app.screen.query("#host-info _RowView").first()
        await pilot.double_click(row, offset=(row.region.width - 2, 0))

        assert app.screen.get_selected_text() is None


@pytest.mark.anyio
async def test_copied_rows_of_a_card_stay_on_their_lines(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, "abitti2-info") != ["Not available yet."]
        )
        await pilot.pause()

        rows = app.screen.query(
            "#abitti2-info _RowView .row-label, #abitti2-info _RowView .row-value"
        )
        app.screen.selections = {
            text: textual.selection.SELECT_ALL for text in rows if text.region
        }

        assert app.screen.get_selected_text().splitlines()[:2] == [
            "Version:             1.42.0",
            "Name:                some-name",
        ]


def _host_version(app):
    return app.screen.query("#host-info .row-value").first()


async def _wait_for_host_card(pilot):
    await _wait_until(
        pilot,
        lambda: _card_lines(pilot.app, "host-info") != ["Not available yet."],
    )
    await pilot.pause()


@pytest.mark.anyio
async def test_click_switches_a_text_and_back(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        version = _host_version(app)

        for expected in ("indium.img", "Indium"):
            await pilot.click(version)
            assert _text(version) == expected
            # The focus and its highlight would be left behind.
            assert app.focused is not version


@pytest.mark.anyio
@pytest.mark.parametrize("key", ["enter", "space"])
async def test_keys_switch_a_focused_text(api, make_report, key):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        version = _host_version(app)

        async with asyncio.timeout(10):
            while app.focused is not version:
                await pilot.press("tab")

        for expected in ("indium.img", "Indium"):
            await pilot.press(key)
            assert _text(version) == expected


@pytest.mark.anyio
async def test_only_the_focused_switch_marks_its_state(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        state = app.screen.query_one("#auto-control-value")
        started_at = app.screen.query("#controller-info _SwitchText")[1]

        for widget, is_marked in (
            (started_at, False),
            (_switch(app), True),
            (started_at, False),
        ):
            widget.focus()
            await _wait_until(pilot, lambda widget=widget: app.focused is widget)
            await pilot.pause()
            assert state.has_class("-switch-focused") is is_marked


@pytest.mark.anyio
async def test_only_a_text_with_another_one_is_underlined(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)

        version, name = list(app.screen.query("#host-info .row-value"))[:2]
        assert version.rich_style.underline
        assert version.focusable
        assert not name.rich_style.underline
        assert not name.focusable


@pytest.mark.anyio
async def test_switched_text_stays_switched_over_reports(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        await pilot.click(_host_version(app))

        report = make_report()
        report["os"]["puavo_os_image_name"] = "newer.img"
        await api.websocket.send_status_report(report)

        await _wait_until(pilot, lambda: _text(_host_version(app)) == "newer.img")


@pytest.mark.anyio
@pytest.mark.parametrize("times", [2, 3])
async def test_repeated_clicks_leave_a_text_as_it_was(api, make_report, times):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        version = _host_version(app)

        await pilot.click(version, times=times)

        assert _text(version) == "Indium"


@pytest.mark.anyio
async def test_dragging_over_a_text_does_not_switch_it(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _wait_for_host_card(pilot)
        version = _host_version(app)

        # Posted to the app, which makes a click of these like it does of
        # what comes from a terminal, unlike the pilot.
        for event_type, x in (
            (textual.events.MouseDown, 0),
            (textual.events.MouseMove, 3),
            (textual.events.MouseUp, 3),
        ):
            app.post_message(
                event_type(
                    None,
                    x=version.region.x + x,
                    y=version.region.y,
                    delta_x=0,
                    delta_y=0,
                    button=1,
                    shift=False,
                    meta=False,
                    ctrl=False,
                )
            )
            await pilot.pause()

        assert app.screen.get_selected_text()
        assert _text(version) == "Indium"


@pytest.mark.anyio
async def test_status_report_is_not_queried(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: _age_line(app) is not None)
        await pilot.pause(0.2)

        # The report came over the websocket, nothing else was asked for
        # beyond what the fake API always answers.
        assert api.requests == []


@pytest.mark.anyio
async def test_status_cards_mark_problems(api, make_report):
    api.report = make_report(
        started_ago=10,
        free_bytes=0,
        cert_expires_in_days=2,
        exam_package={
            "state": "running",
            "scheduled_start_time": _from_now(hours=-3),
            "scheduled_end_time": _from_now(minutes=-1, seconds=-10),
            "started_at": _from_now(hours=-3),
        },
        next_exam_packages=[
            {
                "start_time": _from_now(hours=-1, minutes=-1),
                "end_time": _from_now(hours=1, minutes=1),
                "locked": False,
            }
        ],
    )

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: "⚠" in _card_title(app, "host-info"))

        for card_id in _CARD_IDS:
            assert _card_title(app, card_id).endswith("⚠")
        assert _card_lines(app, "controller-info")[1].endswith(" ⚠")
        assert _card_lines(app, "abitti2-info")[2].endswith(" ⚠")
        assert _card_lines(app, "host-info")[3] == "Free disk space: Critical ⚠"
        package_lines = _card_lines(app, "current-exam-package")
        assert package_lines[0] == "State: Running (overtime) ⚠"
        assert package_lines[3].endswith(" ⚠")
        assert _card_lines(app, "next-exam-package")[0].endswith(" ⚠")

        _switch_texts(app)
        await pilot.pause()

        assert _card_lines(app, "controller-info")[1].endswith("seconds ago ⚠")
        assert _card_lines(app, "abitti2-info")[2].endswith(": 2 days left ⚠")
        package_lines = _card_lines(app, "current-exam-package")
        assert package_lines[3].endswith(": 1 minute ago ⚠")
        assert _card_lines(app, "next-exam-package")[0].endswith(": 1 hour late ⚠")


def _are_status_cards_empty(app):
    return all(
        _card_lines(app, card_id) == ["Not available yet."] for card_id in _CARD_IDS
    )


@pytest.mark.anyio
async def test_status_cards_are_empty_without_a_status_report(
    api, make_v5_status_report
):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        api_error = app.screen.query_one(".api-error", Static)

        # There is no status report yet.
        await _wait_until_connected(pilot)
        await pilot.pause(0.2)
        assert _are_status_cards_empty(app)
        assert not api_error.display

        await api.websocket.send_status_report(make_v5_status_report())
        await _wait_until(pilot, lambda: not _are_status_cards_empty(app))


@pytest.mark.anyio
async def test_invalid_status_report_is_told_about(api, make_report):
    api.report = make_report()
    api.report["abitti2"]["domain"] = "not-abitti.example.invalid"

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        api_error = app.screen.query_one(".api-error", Static)
        await _wait_until(pilot, lambda: "invalid domain" in _text(api_error))

        assert _are_status_cards_empty(app)
        assert not app.screen.query_one("#status-age").display


def _age_line(app):
    widget = app.screen.query_one("#status-age", Static)
    return _text(widget) if widget.display else None


def _age_seconds(app):
    match = re.fullmatch(r"Status received (\d+) seconds? ago", _age_line(app))
    assert match
    return int(match.group(1))


@pytest.mark.anyio
async def test_age_of_the_first_status_report_is_shown(api, make_report):
    api.report = make_report()
    api.report["created_at"] = _from_now(minutes=-5, seconds=-10)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: _age_line(app) is not None)

        # Counted in seconds, however long ago it was.
        assert 310 <= _age_seconds(app) < 330


@pytest.mark.anyio
async def test_age_of_the_status_report_grows(api, make_report, mocker):
    mocker.patch.object(screens, "_CLOCK_INTERVAL_SEC", 0.2)
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: _age_line(app) is not None)

        await _wait_until(
            pilot, lambda: _age_line(app) == "Status received 2 seconds ago"
        )


@pytest.mark.anyio
async def test_status_age_follows_the_pushed_reports(
    api, make_report, make_v5_status_report
):
    api.report = make_report()
    api.report["created_at"] = _from_now(hours=-2)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: _age_line(app) is not None)
        assert _age_seconds(app) >= 7200

        pushed_report = make_v5_status_report()
        pushed_report["created_at"] = _from_now()
        await api.websocket.send_status_report(pushed_report)
        await _wait_until(pilot, lambda: _age_seconds(app) < 60)


@pytest.mark.anyio
@pytest.mark.parametrize("width", [80, 160])
async def test_status_age_is_centered_below_the_cards(api, make_report, width):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(width, 80)) as pilot:
        await _wait_until(pilot, lambda: _age_line(app) is not None)
        await pilot.pause()

        line = app.screen.query_one("#status-age", Static)
        cards = app.screen.query_one(ktp_controller.tui.status.StatusCards)
        assert line.region.y == cards.region.bottom + 1
        assert line.region.x == cards.region.x
        assert line.region.width == cards.region.width
        assert line.styles.text_align == "center"


@pytest.mark.anyio
async def test_status_age_is_hidden_without_a_status(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        # There is no status report yet.
        await _wait_until_connected(pilot)
        await pilot.pause(0.2)
        assert _age_line(app) is None

        await api.websocket.send_status_report(make_v5_status_report())
        await _wait_until(pilot, lambda: _age_line(app) is not None)

        await api.websocket.go_down()
        await _wait_until(pilot, lambda: _age_line(app) is None)


@pytest.mark.anyio
async def test_status_cards_follow_the_pushed_reports(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)

        def idle_line():
            return _card_lines(app, "controller-info")[-1]

        await api.websocket.send_status_report(make_v5_status_report(is_idle=False))
        await _wait_until(pilot, lambda: idle_line() == "Idle: No")

        # Other messages are ignored.
        await api.websocket.send(ktp_controller.messages.Abitti2StatsChangedMessage())
        next_exam_package = _next_exam_package(
            start_time=_from_now(days=1),
            end_time=_from_now(days=1, hours=1),
            locked=False,
        )
        await api.websocket.send_status_report(
            make_v5_status_report(is_idle=True, next_exam_packages=[next_exam_package])
        )
        await _wait_until(pilot, lambda: idle_line() == "Idle: Yes")
        await _wait_until(
            pilot,
            lambda: _card_lines(app, "next-exam-package")[-1] == "Locked: No",
        )


@pytest.mark.anyio
async def test_views_are_cleared_while_disconnected(api, make_report):
    api.report = make_report()
    api.jobs = [_job("a", "pending")]
    api.add_events(3)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:

        def api_error_text():
            return _text(app.screen.query_one(".api-error", Static))

        await _wait_until(pilot, lambda: not _are_status_cards_empty(app))

        await api.websocket.go_down()
        await _wait_until(pilot, lambda: _are_status_cards_empty(app))
        assert api_error_text() == "Not connected to the API"

        await pilot.press("e")
        await pilot.pause(0.3)
        log = app.screen.query_one(Log)
        assert log.line_count == 0
        assert api_error_text() == "Not connected to the API"

        api.websocket.come_back()
        await _wait_until(pilot, lambda: log.line_count == 3)
        await api.websocket.go_down()
        await _wait_until(pilot, lambda: log.line_count == 0)

        await pilot.press("j")
        await pilot.pause(0.3)
        create = app.screen.query_one("#create-job-action", Button)
        assert not _job_rows(app)
        assert create.disabled

        api.websocket.come_back()
        await _wait_until(pilot, lambda: _job_rows(app) and not create.disabled)
        await api.websocket.go_down()
        await _wait_until(pilot, lambda: not _job_rows(app) and create.disabled)

        api.websocket.come_back()
        await pilot.press("m")
        await _wait_until(pilot, lambda: not _are_status_cards_empty(app))


@pytest.mark.anyio
async def test_disconnected_agent_is_told_about(api, make_report):
    # Without auto control the exam package has a button.
    api.report = make_report(
        exam_package={
            "state": "running",
            "scheduled_start_time": _from_now(hours=-1),
            "scheduled_end_time": _from_now(hours=2),
            "started_at": _from_now(hours=-1),
        }
    )
    api.report["ktp_controller"]["is_auto_control_enabled"] = False

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(pilot, lambda: not _are_status_cards_empty(app))
        api_error = app.screen.query_one(".api-error", Static)
        switch = app.screen.query_one("#auto-control-switch")
        button = app.screen.query_one("#current-exam-package Button", Button)
        assert not switch.disabled
        assert not button.disabled

        await api.websocket.send_agent_connection(False)
        await _wait_until(pilot, lambda: switch.disabled)
        assert button.disabled
        assert api_error.display
        assert _text(api_error) == "Agent is not connected"
        # What was last known stays.
        assert not _are_status_cards_empty(app)
        assert _age_line(app) is not None

        await api.websocket.send_agent_connection(True)
        await _wait_until(pilot, lambda: not switch.disabled)
        assert not button.disabled
        assert not api_error.display


@pytest.mark.anyio
async def test_disconnected_agent_explains_a_stale_status(api, make_report):
    api.report = make_report()
    api.report["created_at"] = _from_now(minutes=-5)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:

        def auto_control_lines():
            return "\n".join(_card_lines(app, "controller-info"))

        await _wait_until(pilot, lambda: not _are_status_cards_empty(app))
        assert "(no recent status)" in auto_control_lines()

        await api.websocket.send_agent_connection(False)
        await _wait_until(
            pilot, lambda: "(no recent status)" not in auto_control_lines()
        )


@pytest.mark.anyio
async def test_jobs_cannot_be_created_while_disconnected(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("j")
        await _wait_until_connected(pilot)
        await pilot.click("#create-job-action")
        create = app.screen.query_one("#create", Button)
        assert not create.disabled

        await api.websocket.go_down()
        await _wait_until(pilot, lambda: create.disabled)

        api.websocket.come_back()
        await _wait_until(pilot, lambda: not create.disabled)


@pytest.mark.anyio
@pytest.mark.parametrize(("width", "columns"), [(80, 1), (120, 2), (160, 3)])
async def test_status_cards_are_side_by_side_if_there_is_room(api, width, columns):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(width, 40)) as pilot:
        await pilot.pause(0.2)
        cards = app.screen.query(".titled-frame")

        assert len({card.region.x for card in cards if card.region}) == columns


@pytest.mark.anyio
async def test_host_start_time_does_not_depend_on_the_age_of_the_report(
    api, make_report
):
    api.report = make_report()
    # A report made an hour ago, when the uptime was what it says.
    created_at = _from_now(hours=-1)
    api.report["created_at"] = created_at
    started_at = datetime.datetime.fromisoformat(created_at) - datetime.timedelta(
        seconds=api.report["os"]["stats"]["uptime"]
    )

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, "host-info") != ["Not available yet."]
        )

        assert _local(started_at.isoformat()) in _card_lines(app, "host-info")[2]


@pytest.mark.anyio
async def test_status_cards_of_a_row_are_equally_tall(api, make_report):
    api.report = make_report()

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(160, 40)) as pilot:
        await _wait_until(
            pilot, lambda: _card_lines(app, "host-info") != ["Not available yet."]
        )
        await pilot.pause(0.2)

        heights: dict[int, set[int]] = {}
        for card in app.screen.query_one("StatusCards").children:
            heights.setdefault(card.region.y, set()).add(card.region.height)
        assert [len(row_heights) for row_heights in heights.values()] == [1, 1]


def _switch(app):
    # Also while a modal is on top of it.
    return app.screen_stack[0].query_one(ktp_controller.tui.status.AutoControlSwitch)


def _commands(api):
    return [
        json["command"] for action, json in api.requests if action == "async_command"
    ]


async def _push_auto_control(api, make_v5_status_report, enabled, **kwargs):
    kwargs.setdefault("created_at", datetime.datetime.now(datetime.UTC))
    await api.websocket.send_status_report(
        make_v5_status_report(is_auto_control_enabled=enabled, **kwargs)
    )


@pytest.mark.anyio
async def test_auto_control_switch_follows_the_reports(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        # There is nothing to switch without a report.
        assert not app.screen.query_one("#auto-control").display

        for enabled in (True, False, True):
            await _push_auto_control(api, make_v5_status_report, enabled)
            await _wait_until(
                pilot,
                lambda enabled=enabled: (
                    app.screen.query_one("#auto-control").display
                    and _switch(app).value is enabled
                ),
            )
            assert not _switch(app).disabled
            # Auto control being off is worth a warning.
            state = "On" if enabled else "Off ⚠"
            assert f"Auto control: {state}" in _card_lines(app, "controller-info")
            assert _card_title(app, "controller-info").endswith("⚠") is not enabled

        assert _commands(api) == []


@pytest.mark.anyio
@pytest.mark.parametrize("theme", ["textual-dark", "textual-light"])
async def test_auto_control_switch_stands_out(api, make_v5_status_report, theme):
    app = ktp_controller.tui.main.KtpTuiApp()
    app.theme = theme
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)

        for enabled, color in ((False, "warning"), (True, "success")):
            await _push_auto_control(api, make_v5_status_report, enabled)
            await _wait_until(
                pilot,
                lambda enabled=enabled: (
                    app.screen.query_one("#auto-control").display
                    and _switch(app).has_class("-on") is enabled
                ),
            )
            switch = _switch(app)
            style = switch.get_component_rich_style("switch--slider")
            thumb = textual.color.Color.from_rich_color(style.color)
            track = textual.color.Color.from_rich_color(style.bgcolor)
            card = switch.background_colors[1]
            assert (
                thumb.rgb == textual.color.Color.parse(app.theme_variables[color]).rgb
            )
            # The empty part of the track is not lost in the card.
            assert abs(track.brightness - card.brightness) > 0.15


@pytest.mark.anyio
async def test_auto_control_is_enabled_at_once(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, False)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        await pilot.click(ktp_controller.tui.status.AutoControlSwitch)
        await _wait_until(pilot, lambda: _commands(api) == ["enable_auto_control"])

        assert isinstance(app.screen, screens.MainScreen)
        # Not before a report says so.
        assert not _switch(app).value


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [True, False])
async def test_auto_control_switch_is_not_focused_by_a_click(
    api, make_v5_status_report, enabled
):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, enabled)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        await pilot.click(ktp_controller.tui.status.AutoControlSwitch)
        if enabled:
            # Disabling is confirmed first.
            await _wait_until(
                pilot,
                lambda: isinstance(app.screen, screens.DisableAutoControlScreen),
            )
            await pilot.press("escape")
            await _wait_until(pilot, lambda: isinstance(app.screen, screens.MainScreen))
        await pilot.pause()

        assert app.focused is not _switch(app)
        state = app.screen.query_one("#auto-control-value")
        assert not state.has_class("-switch-focused")


@pytest.mark.anyio
@pytest.mark.parametrize("key", ["enter", "escape"])
async def test_auto_control_disabling_is_cancelled_by_default(
    api, make_v5_status_report, key
):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, True)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        _switch(app).focus()
        await pilot.press("space")
        await _wait_until(
            pilot,
            lambda: isinstance(app.screen, screens.DisableAutoControlScreen),
        )
        assert app.focused is not None
        assert app.focused.id == "cancel"

        await pilot.press(key)
        await _wait_until(pilot, lambda: isinstance(app.screen, screens.MainScreen))
        await pilot.pause(0.2)

        assert _commands(api) == []
        assert _switch(app).value


@pytest.mark.anyio
async def test_auto_control_is_disabled_after_confirming(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, True)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        await pilot.click(ktp_controller.tui.status.AutoControlSwitch)
        await _wait_until(
            pilot,
            lambda: isinstance(app.screen, screens.DisableAutoControlScreen),
        )
        await pilot.click("#disable")
        await _wait_until(pilot, lambda: _commands(api) == ["disable_auto_control"])

        assert _switch(app).value


@pytest.mark.anyio
async def test_auto_control_disabling_needs_a_connection(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, True)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)
        await pilot.click(ktp_controller.tui.status.AutoControlSwitch)
        await _wait_until(
            pilot,
            lambda: isinstance(app.screen, screens.DisableAutoControlScreen),
        )
        disable = app.screen.query_one("#disable", Button)

        await api.websocket.go_down()
        await _wait_until(pilot, lambda: disable.disabled)
        api.websocket.come_back()
        await _wait_until(pilot, lambda: not disable.disabled)


@pytest.mark.anyio
async def test_auto_control_switch_is_disabled_by_an_old_report(
    api, make_v5_status_report
):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        old = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=36)
        await _push_auto_control(api, make_v5_status_report, True, created_at=old)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        assert _switch(app).disabled
        assert "Auto control: On (no recent status)" in _card_lines(
            app, "controller-info"
        )

        recent = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=30)
        await _push_auto_control(api, make_v5_status_report, True, created_at=recent)
        await _wait_until(pilot, lambda: not _switch(app).disabled)
        assert "Auto control: On" in _card_lines(app, "controller-info")


@pytest.mark.anyio
async def test_auto_control_failure_is_told_about(api, make_v5_status_report):
    api.errors["async_command"] = _http_error(503, "Agent is not connected")

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(notifications=True) as pilot:
        await _wait_until_connected(pilot)
        await _push_auto_control(api, make_v5_status_report, False)
        await _wait_until(pilot, lambda: app.screen.query_one("#auto-control").display)

        await pilot.click(ktp_controller.tui.status.AutoControlSwitch)
        await _wait_until(pilot, lambda: bool(app._notifications))

        assert [notification.message for notification in app._notifications] == [
            "Enabling auto control failed: Agent is not connected"
        ]
        assert not _switch(app).value


# Everything of the cards fits, so that the button can be clicked.
_TALL = (120, 60)


def _state_button(app):
    # Also while a modal is on top of it.
    return app.screen_stack[0].query_one("#exam-package-state Button", Button)


def _state_row_is_shown(app):
    return app.screen_stack[0].query_one("#exam-package-state").display


async def _push_exam_package(
    api, make_v5_status_report, state, *, auto_control=False, created_at=None
):
    now = datetime.datetime.now(datetime.UTC)
    await api.websocket.send_status_report(
        make_v5_status_report(
            is_auto_control_enabled=auto_control,
            created_at=created_at or now,
            current_exam_package={
                "uuid": str(uuid.uuid4()),
                "state": state,
                "state_changed_at": None if state is None else now,
                "started_at": None if state in (None, "ready") else now,
                "archived_at": now if state == "archived" else None,
                "scheduled_start_time": now,
                "scheduled_end_time": now + datetime.timedelta(hours=1),
                "scheduled_lock_time": now,
                "locked": True,
            },
        )
    )


async def _wait_until_button(pilot, caption, *, enabled):
    await _wait_until(
        pilot,
        lambda: (
            _state_row_is_shown(pilot.app)
            and str(_state_button(pilot.app).label) == caption
            and _state_button(pilot.app).disabled is not enabled
        ),
    )


async def _send_command_result(api, command_uuid, *, error_message=None):
    status = ktp_controller.messages.CommandStatus.OK
    if error_message is not None:
        status = ktp_controller.messages.CommandStatus.ERROR
    await api.websocket.send(
        ktp_controller.messages.CommandResultMessage(
            data=ktp_controller.messages.CommandResultData(
                command_uuid=command_uuid,
                command_status=status,
                error_message=error_message,
            )
        )
    )


def _notifications(app):
    return [notification.message for notification in app._notifications]


@pytest.mark.anyio
async def test_exam_package_button_follows_the_state(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        assert not _state_row_is_shown(app)

        for state, caption, enabled in (
            (None, "prepare", True),
            ("ready", "start", True),
            ("running", "stop", True),
            ("stopping", "stop", False),
            ("stopped", "archive", True),
            ("archived", "archive", False),
        ):
            await _push_exam_package(api, make_v5_status_report, state)
            await _wait_until_button(pilot, caption, enabled=enabled)
            value = app.screen.query_one("#exam-package-state-value", Static)
            assert _text(value) == ("???" if state is None else state.capitalize())

        # Without a current exam package there is nothing to change.
        await api.websocket.send_status_report(
            make_v5_status_report(created_at=datetime.datetime.now(datetime.UTC))
        )
        await _wait_until(pilot, lambda: not _state_row_is_shown(app))
        assert _card_lines(app, "current-exam-package") == ["Not available yet."]


@pytest.mark.anyio
async def test_exam_package_button_is_hidden_while_auto_control_is_on(
    api, make_v5_status_report
):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        old = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=36)

        for auto_control, created_at in (
            (True, None),
            (False, None),
            (True, old),
        ):
            await _push_exam_package(
                api,
                make_v5_status_report,
                "ready",
                auto_control=auto_control,
                created_at=created_at,
            )
            await _wait_until(
                pilot,
                lambda auto_control=auto_control: (
                    _state_row_is_shown(app)
                    and _state_button(app).display is not auto_control
                ),
            )
            value = app.screen.query_one("#exam-package-state-value", Static)
            assert _text(value) == "Ready"


@pytest.mark.anyio
async def test_exam_package_button_needs_a_fresh_report(api, make_v5_status_report):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, "ready")
        await _wait_until_button(pilot, "start", enabled=True)

        old = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=36)
        await _push_exam_package(api, make_v5_status_report, "ready", created_at=old)
        await _wait_until_button(pilot, "start", enabled=False)
        assert _state_button(app).display


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("state", "caption", "command"),
    [
        (None, "prepare", "prepare_current_exam_package"),
        ("ready", "start", "start_current_exam_package"),
        ("stopped", "archive", "archive_current_exam_package"),
    ],
)
async def test_exam_package_command_is_sent_at_once(
    api, make_v5_status_report, state, caption, command
):
    command_uuid = str(uuid.uuid4())
    api.replies["async_command"] = command_uuid

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=_TALL, notifications=True) as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, state)
        await _wait_until_button(pilot, caption, enabled=True)

        await pilot.click("#exam-package-state Button")
        await _wait_until(pilot, lambda: _commands(api) == [command])
        assert isinstance(app.screen, screens.MainScreen)
        # Not again before the result has arrived.
        await _wait_until_button(pilot, caption, enabled=False)

        await _send_command_result(api, command_uuid)
        await _wait_until_button(pilot, caption, enabled=True)
        assert _notifications(app) == []


@pytest.mark.anyio
@pytest.mark.parametrize("confirm", [True, False])
async def test_exam_package_stopping_is_confirmed(api, make_v5_status_report, confirm):
    api.replies["async_command"] = str(uuid.uuid4())

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=_TALL) as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, "running")
        await _wait_until_button(pilot, "stop", enabled=True)

        await pilot.click("#exam-package-state Button")
        await _wait_until(
            pilot, lambda: isinstance(app.screen, screens.StopExamPackageScreen)
        )
        assert app.focused is not None
        assert app.focused.id == "cancel"
        assert _commands(api) == []

        await pilot.click("#stop" if confirm else "#cancel")
        await _wait_until(pilot, lambda: isinstance(app.screen, screens.MainScreen))
        await pilot.pause(0.2)

        assert _commands(api) == (["stop_current_exam_package"] if confirm else [])


@pytest.mark.anyio
@pytest.mark.parametrize("is_result_early", [False, True])
async def test_exam_package_command_refusal_is_told_about(
    api, make_v5_status_report, mocker, is_result_early
):
    command_uuid = str(uuid.uuid4())
    reply = asyncio.Event()

    async def async_command(_command):
        await reply.wait()
        return command_uuid

    mocker.patch.object(ktp_controller.api.client, "async_command", async_command)

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=_TALL, notifications=True) as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, "ready")
        await _wait_until_button(pilot, "start", enabled=True)
        await pilot.click("#exam-package-state Button")
        await _wait_until_button(pilot, "start", enabled=False)

        # The result of a command of someone else is of no interest.
        await _send_command_result(api, str(uuid.uuid4()), error_message="other")
        if not is_result_early:
            reply.set()
        await _send_command_result(api, command_uuid, error_message="not now")
        if is_result_early:
            await pilot.pause(0.2)
            assert _notifications(app) == []
            reply.set()

        await _wait_until_button(pilot, "start", enabled=True)
        await _wait_until(pilot, lambda: bool(app._notifications))
        assert _notifications(app) == ["Starting the exam package failed: not now"]


@pytest.mark.anyio
async def test_exam_package_command_send_failure_is_told_about(
    api, make_v5_status_report
):
    api.errors["async_command"] = _http_error(503, "Agent is not connected")

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=_TALL, notifications=True) as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, "ready")
        await _wait_until_button(pilot, "start", enabled=True)

        await pilot.click("#exam-package-state Button")
        await _wait_until(pilot, lambda: bool(app._notifications))

        assert _notifications(app) == [
            "Starting the exam package failed: Agent is not connected"
        ]
        await _wait_until_button(pilot, "start", enabled=True)


@pytest.mark.anyio
async def test_exam_package_command_is_forgotten_after_a_disconnect(
    api, make_v5_status_report
):
    api.replies["async_command"] = str(uuid.uuid4())

    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=_TALL) as pilot:
        await _wait_until_connected(pilot)
        await _push_exam_package(api, make_v5_status_report, "ready")
        await _wait_until_button(pilot, "start", enabled=True)
        await pilot.click("#exam-package-state Button")
        await _wait_until_button(pilot, "start", enabled=False)

        # No result is going to arrive anymore.
        await api.websocket.go_down()
        await _wait_until(pilot, lambda: not app.api_state.is_connected)
        api.websocket.come_back()
        await _wait_until_connected(pilot)

        await _push_exam_package(api, make_v5_status_report, "ready")
        await _wait_until_button(pilot, "start", enabled=True)


@pytest.fixture
def dev_run(mocker):
    mocker.patch.object(ktp_controller.tui.main.SETTINGS, "domain", "dev-run.invalid")
    return mocker.patch.object(ktp_controller.examomatic.mock.client, "set_exam_info")


def _notifications(app):
    return [notification.message for notification in app._notifications]


async def _open_examomatic_mock(pilot):
    await pilot.press("ctrl+e")
    assert isinstance(pilot.app.screen, screens.ExamomaticMockScreen)


@pytest.mark.anyio
async def test_exam_is_scheduled_with_the_values_of_the_form(api, dev_run):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(80, 40)) as pilot:
        await _open_examomatic_mock(pilot)
        app.screen.query_one("#exam_title", Select).value = "Integraatiotestikoe2"
        app.screen.query_one("#seconds_until_start", Input).value = "-60"
        app.screen.query_one("#number_of_duplicates", Input).value = "2"
        await pilot.click("#schedule")
        await _wait_until(pilot, lambda: _notifications(app))

        assert isinstance(app.screen, screens.MainScreen)
        assert _notifications(app) == ["Scheduled Integraatiotestikoe2"]
        dev_run.assert_awaited_once_with(
            exam_title="Integraatiotestikoe2",
            seconds_until_start=-60,
            duration_seconds=900,
            lock_time_duration_seconds=30,
            number_of_duplicates=2,
        )


@pytest.mark.anyio
async def test_only_exams_with_a_file_can_be_scheduled(api, dev_run):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(80, 40)) as pilot:
        await _open_examomatic_mock(pilot)
        select = app.screen.query_one("#exam_title", Select)
        titles = [value for _prompt, value in select._options]

        assert "Integraatiotestikoe1" in titles
        # Its file is missing.
        assert "exam1" not in titles


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("duration_seconds", "0", "Duration in seconds must be at least 1"),
        ("number_of_duplicates", "", "Number of duplicates must be a whole number"),
    ],
)
async def test_invalid_exam_is_not_scheduled(api, dev_run, field, value, error):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(80, 40)) as pilot:
        await _open_examomatic_mock(pilot)
        app.screen.query_one(f"#{field}", Input).value = value
        await pilot.click("#schedule")

        assert isinstance(app.screen, screens.ExamomaticMockScreen)
        assert _text(app.screen.query_one("#examomatic-mock-error")) == error
        dev_run.assert_not_awaited()


@pytest.mark.anyio
async def test_failure_to_schedule_an_exam_is_notified(api, dev_run):
    dev_run.side_effect = _http_error(500, "[not markup]")
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(80, 40)) as pilot:
        await _open_examomatic_mock(pilot)
        await pilot.click("#schedule")
        await _wait_until(pilot, lambda: _notifications(app))

        assert _notifications(app) == [
            "Scheduling the exam package failed: [not markup]"
        ]


@pytest.mark.anyio
@pytest.mark.parametrize("cancel", ["enter", "escape", "#cancel"])
async def test_cancelled_exam_is_not_scheduled(api, dev_run, cancel):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test(size=(80, 40)) as pilot:
        await _open_examomatic_mock(pilot)
        if cancel.startswith("#"):
            await pilot.click(cancel)
        else:
            await pilot.press(cancel)

        assert isinstance(app.screen, screens.MainScreen)
        dev_run.assert_not_awaited()


@pytest.mark.anyio
async def test_developer_shortcuts_work_only_in_dev_run(api):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:
        await pilot.press("ctrl+e")
        assert isinstance(app.screen, screens.MainScreen)


@pytest.mark.anyio
async def test_footer_lists_the_developer_shortcut_in_dev_run(api, dev_run):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:

        def footer_keys():
            return [
                (key.key_display, key.description)
                for key in app.screen.query(FooterKey)
            ]

        await _wait_until(pilot, lambda: ("^e", "Exam-O-Matic Mock") in footer_keys())


@pytest.mark.anyio
async def test_click_on_the_footer_opens_the_examomatic_mock(api, dev_run):
    app = ktp_controller.tui.main.KtpTuiApp()
    async with app.run_test() as pilot:

        def shortcuts():
            return [
                key
                for key in app.screen.query(FooterKey)
                if key.description == "Exam-O-Matic Mock"
            ]

        await _wait_until(pilot, shortcuts)
        await pilot.click(shortcuts()[0])
        await _wait_until(
            pilot, lambda: isinstance(app.screen, screens.ExamomaticMockScreen)
        )
