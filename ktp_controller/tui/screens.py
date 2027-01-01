# Standard library imports
import asyncio
import datetime
import json
import typing

# Third-party imports
import httpx2
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.validation import Function
from textual.widgets import (
    Button,
    Collapsible,
    Footer,
    Header,
    Input,
    Log,
    MaskedInput,
    Select,
    Static,
)
from textual.worker import Worker

# Internal imports
import ktp_controller.api.client
import ktp_controller.background_jobs
import ktp_controller.examomatic.mock.utils
import ktp_controller.messages
import ktp_controller.tui.connection
import ktp_controller.tui.status

__all__ = [
    "ConnectionAware",
    "CreateJobScreen",
    "DisableAutoControlScreen",
    "EventScreen",
    "ExamomaticMockScreen",
    "JobsScreen",
    "MainScreen",
    "StopExamPackageScreen",
    "error_detail",
]


_REFRESH_INTERVAL_SEC = 2.0

_CLOCK_INTERVAL_SEC = 5.0

# A clock tick this close to the next one stands for it.
_CLOCK_MARGIN_SEC = 0.25

# How long a finished background job stays on the list.
_FINISHED_JOB_VISIBILITY = datetime.timedelta(hours=24)

# The most the API returns at once.
_EVENT_LIMIT = 1000


def _localtimestr(value: str) -> str:
    return ktp_controller.tui.status.format_time(datetime.datetime.fromisoformat(value))


def error_detail(api_error: httpx2.HTTPError) -> str:
    if isinstance(api_error, httpx2.HTTPStatusError):
        try:
            return str(api_error.response.json()["detail"])
        except (ValueError, KeyError):
            pass
    return str(api_error)


_NOT_CONNECTED_TEXT = "Not connected to the API"
_AGENT_NOT_CONNECTED_TEXT = "Agent is not connected"

# What is being done by a command for the current exam package.
_EXAM_PACKAGE_ACTIONS = {
    ktp_controller.messages.Command.PREPARE_CURRENT_EXAM_PACKAGE: "Preparing",
    ktp_controller.messages.Command.START_CURRENT_EXAM_PACKAGE: "Starting",
    ktp_controller.messages.Command.STOP_CURRENT_EXAM_PACKAGE: "Stopping",
    ktp_controller.messages.Command.ARCHIVE_CURRENT_EXAM_PACKAGE: "Archiving",
}


def _clock_tick(now: datetime.datetime) -> tuple[datetime.datetime, float]:
    """The time to show at now, and the seconds to the next tick.

    The ticks are at the multiples of the interval.
    """
    delay = _CLOCK_INTERVAL_SEC - now.timestamp() % _CLOCK_INTERVAL_SEC
    if delay < _CLOCK_MARGIN_SEC:
        return now + datetime.timedelta(seconds=delay), delay + _CLOCK_INTERVAL_SEC
    return now, delay


class _Clock(Static):
    """The local time."""

    class Ticked(Message):
        """Posted at every tick, for what is redrawn along with the clock."""

    DEFAULT_CSS = """
    _Clock {
      dock: right;
      width: auto;
      padding: 0 1;
      color: $footer-description-foreground;
      background: $footer-description-background;
    }
    """

    def on_mount(self) -> None:
        self.__tick()

    def __tick(self) -> None:
        shown, delay = _clock_tick(datetime.datetime.now().astimezone())
        self.update(shown.strftime("%H:%M:%S"))
        self.set_timer(delay, self.__tick)
        self.post_message(self.Ticked())


class _ClockFooter(Footer):
    """The footer with the local time at its right end."""

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield _Clock()


class ConnectionAware:
    """Told when the websocket connection to the API is made or lost."""

    def connection_changed(self) -> None:
        raise NotImplementedError


def _api_state(screen: Screen[typing.Any]) -> ktp_controller.tui.connection.ApiState:
    # The app cannot be imported here, it imports this module.
    state: ktp_controller.tui.connection.ApiState = screen.app.api_state  # type: ignore[attr-defined]
    return state


class _ApiScreen(Screen[None]):
    """A screen whose content comes from the API."""

    DEFAULT_CSS = """
    .api-error {
      color: $error;
      height: auto;
    }

    .titled-frame {
      border: round $accent;
    }

    /* Terminals have only one font size, so a title gets its size
       from a band of its own. */
    .frame-title {
      width: 1fr;
      height: 3;
      content-align: center middle;
      background: $panel;
      text-style: bold;
      margin-bottom: 1;
    }
    """

    def show_api_error(self, error: str) -> None:
        api_error_widget = self.query_one(".api-error", Static)
        api_error_widget.update(error)
        api_error_widget.display = bool(error)


class _PollingScreen(_ApiScreen, ConnectionAware):
    """A screen which keeps its content up to date by polling the API,
    for as long as it is the visible one and the API is connected.
    """

    async def refresh_data(self) -> None:
        raise NotImplementedError

    async def handle_api_availability(self, is_available: bool) -> None:
        """Told after every refresh whether the API answered."""

    async def clear(self) -> None:
        """Removes the content, which might not be true anymore."""
        raise NotImplementedError

    def poll_now(self) -> None:
        """Refreshes the content without waiting for the next round."""
        if _api_state(self).is_connected:
            self.run_worker(self.__poll, group="poll", exclusive=True)

    def connection_changed(self) -> None:
        is_connected = _api_state(self).is_connected
        if is_connected:
            self.poll_now()
        elif is_connected is False:
            self.show_api_error(_NOT_CONNECTED_TEXT)
            # Replaces the polling. The annotation tells mypy that,
            # unlike polling, this returns.
            _: Worker[None] = self.run_worker(self.clear, group="poll", exclusive=True)

    def on_mount(self) -> None:
        self.connection_changed()

    def on_screen_resume(self) -> None:
        # The first resume can come before the widgets are there, then
        # on_mount() starts polling.
        if self.is_mounted:
            self.connection_changed()

    def on_screen_suspend(self) -> None:
        self.workers.cancel_group(self, "poll")

    async def __refresh(self) -> None:
        error = ""
        try:
            await self.refresh_data()
        except (httpx2.HTTPError, ValueError) as api_error:
            error = f"API unreachable: {api_error}"
        self.show_api_error(error)
        await self.handle_api_availability(not error)

    async def __poll(self) -> typing.NoReturn:
        while True:
            try:
                await self.__refresh()
            except NoMatches:
                # The widgets are removed before this worker is
                # cancelled when the app is closing.
                pass
            await asyncio.sleep(_REFRESH_INTERVAL_SEC)


def _is_listed_job(job: dict[str, typing.Any], now: datetime.datetime) -> bool:
    if job["finished_at"] is None:
        return True
    finished_at = datetime.datetime.fromisoformat(job["finished_at"])
    return now - finished_at < _FINISHED_JOB_VISIBILITY


# Theme colors, so that they are readable with any theme.
_STATE_STYLES = {
    ktp_controller.background_jobs.BackgroundJobState.PENDING: "$text-warning",
    ktp_controller.background_jobs.BackgroundJobState.RUNNING: "$text-primary",
    ktp_controller.background_jobs.BackgroundJobState.SUCCEEDED: "$text-success",
    ktp_controller.background_jobs.BackgroundJobState.FAILED: "$text-error",
    ktp_controller.background_jobs.BackgroundJobState.CANCELLED: "$foreground 50%",
}


def _format_job_header(job: dict[str, typing.Any]) -> Content:
    # Assembled instead of using markup, which the values could contain.
    return Content.assemble(
        f"{job['job']['type']} ",
        (f"[{job['state']}]", f"bold {_STATE_STYLES[job['state']]}"),
        f" {job['uuid']}",
    )


def _format_job_details(job: dict[str, typing.Any]) -> Content:
    # What was asked for when the job was created.
    spec = json.dumps({"job": job["job"], "when": job["when"]}, ensure_ascii=False)

    times = []
    for title, value in (
        ("created", job["dbrow_created_at"]),
        ("started", job["started_at"]),
        ("finished", job["finished_at"]),
    ):
        # Padded to the width of the longest title, to align the times.
        label = f"{title}:".ljust(len("finished:"))
        times.append(f"{label} {'-' if value is None else _localtimestr(value)}")

    error = ""
    if job["last_error"] is not None:
        error = f"\nerror: {job['last_error']}"

    # Assembled instead of using markup, which the values could contain.
    return Content.assemble(
        f"{spec}\n",
        "\n".join(times),
        (
            error,
            _STATE_STYLES[ktp_controller.background_jobs.BackgroundJobState.FAILED],
        ),
    )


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

    _JobRow Collapsible {
      background: transparent;
      border-top: none;
      padding: 0;
    }

    _JobRow Contents {
      padding: 0 0 0 3;
    }

    /* Narrow enough for the whole first line to fit in 80 columns. */
    _JobRow CollapsibleTitle {
      padding: 0;
    }

    _JobRow Button {
      width: 8;
      min-width: 8;
    }
    """

    def __init__(self, job: dict[str, typing.Any]) -> None:
        super().__init__()
        self.job_uuid: str = job["uuid"]
        self.__job = job

    def compose(self) -> ComposeResult:
        yield Collapsible(
            Static(
                _format_job_details(self.__job), classes="job-details", markup=False
            ),
            # Content works too, and unlike str is not parsed as markup.
            title=_format_job_header(self.__job),  # type: ignore[arg-type]
        )
        button = Button("Cancel", variant="warning", compact=True)
        self.__enable_if_cancellable(button, self.__job)
        yield button

    def __enable_if_cancellable(
        self, button: Button, job: dict[str, typing.Any]
    ) -> None:
        # A hidden button still takes its space, so the rows stay alike.
        button.visible = _is_cancellable(job)
        button.disabled = not button.visible

    def show(self, job: dict[str, typing.Any]) -> None:
        self.__job = job
        # Not composed yet right after mounting.
        for collapsible in self.query(Collapsible):
            collapsible.title = _format_job_header(job)  # type: ignore[assignment]
        for details in self.query(".job-details").results(Static):
            details.update(_format_job_details(job))
        for button in self.query(Button):
            self.__enable_if_cancellable(button, job)


_NOT_BEFORE_FORMAT = "%Y-%m-%d %H:%M"
# The same for MaskedInput: 9 is a digit, the rest are filled in.
_NOT_BEFORE_TEMPLATE = "9999-99-99 99:99;_"

# Each part of a version number has one to three digits, typing a dot
# moves on to the next part.
_VERSION_TEMPLATE = "900.900.900;_"
_VERSION_ERROR = "Version must be like 1.42.0"


def _version_from_field(value: str) -> str:
    # The mask leaves spaces in place of the digits not typed.
    return value.replace(" ", "")


def _is_version(value: str) -> bool:
    try:
        ktp_controller.background_jobs.InstallAbitti2JobArgs(
            version=_version_from_field(value)
        )
    except ValueError:
        return False
    return True


_NewJob: typing.TypeAlias = tuple[
    ktp_controller.background_jobs.Job, ktp_controller.background_jobs.When
]


class CreateJobScreen(ModalScreen[_NewJob | None], ConnectionAware):
    """A form for a new background job. Dismissed with the job and
    when to run it, or with None if cancelled.
    """

    BINDINGS: typing.ClassVar = [Binding("escape", "dismiss(None)", "Cancel")]

    DEFAULT_CSS = """
    CreateJobScreen {
      align: center middle;
    }

    #create-job {
      width: 64;
      height: auto;
      max-height: 100%;
      border: solid $accent;
      background: $surface;
      padding: 0 2;
    }

    #create-job-error {
      color: $error;
    }

    #create-job-buttons {
      height: auto;
      align: center middle;
    }

    #create-job-buttons Button {
      margin: 0 1;
    }
    """

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="create-job", can_focus=False):
            yield Static("Create background job")
            # noop jobs are only for testing, so they are not offered.
            yield Select(
                [
                    (job_type.value, job_type)
                    for job_type in (
                        ktp_controller.background_jobs.BackgroundJobType.INSTALL_ABITTI2,
                    )
                ],
                allow_blank=False,
                id="job-type",
            )
            # No default, installing needs a deliberate choice.
            yield Select(
                [("Latest version", "latest"), ("Specific version", "specific")],
                prompt="Version to install",
                id="job-version-kind",
            )
            # No placeholder, the mask would spread it over its parts.
            yield Static("Version, e.g. 1.42.0", id="job-version-label")
            yield MaskedInput(
                _VERSION_TEMPLATE,
                validators=[Function(_is_version)],
                id="job-version",
            )
            yield Static("Not before (optional)")
            yield MaskedInput(
                _NOT_BEFORE_TEMPLATE,
                placeholder="YYYY-MM-DD HH:MM",
                id="job-not-before",
            )
            yield Static("The job is run when KTP Controller is idle.")
            yield Static(id="create-job-error", markup=False)
            with Horizontal(id="create-job-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Create", id="create", variant="primary")

    def on_mount(self) -> None:
        self.__show_fields_of_selected_type()
        self.connection_changed()

    def connection_changed(self) -> None:
        for button in self.query("#create").results(Button):
            button.disabled = not _api_state(self).is_connected

    @on(Select.Changed)
    def __show_fields_of_selected_type(self) -> None:
        is_specific = self.query_one("#job-version-kind", Select).value == "specific"
        self.query_one("#job-version-label").display = is_specific
        self.query_one("#job-version").display = is_specific

    @on(Select.Changed, "#job-version-kind")
    def __focus_version(self, event: Select.Changed) -> None:
        if event.value == "specific":
            self.query_one("#job-version").focus()

    @on(MaskedInput.Changed, "#job-version")
    def __check_version(self, event: MaskedInput.Changed) -> None:
        # Nothing typed yet is not worth complaining about.
        is_wrong = bool(event.value) and not _is_version(event.value)
        self.query_one("#create-job-error", Static).update(
            _VERSION_ERROR if is_wrong else ""
        )

    def __get_version(self) -> str:
        """Raises ValueError if no version has been chosen."""
        kind = self.query_one("#job-version-kind", Select).value
        if kind == "latest":
            return "latest"
        if kind != "specific":
            raise ValueError("Choose the latest or a specific version")
        value = self.query_one("#job-version", MaskedInput).value
        if not _is_version(value):
            raise ValueError(_VERSION_ERROR)
        return _version_from_field(value)

    def __get_new_job(self) -> _NewJob:
        """Raises ValueError if the form is not filled in correctly."""
        job = ktp_controller.background_jobs.JobAdapter.validate_python(
            {
                "type": self.query_one("#job-type", Select).value,
                "args": {"version": self.__get_version()},
            }
        )

        when: list[typing.Any] = [{"idle": True}]
        not_before = self.query_one("#job-not-before", Input).value.strip()
        if not_before:
            try:
                # The time is given in the local time of the host.
                parsed = datetime.datetime.strptime(
                    not_before, _NOT_BEFORE_FORMAT
                ).astimezone()
            except ValueError as value_error:
                raise ValueError(
                    "Not before must be like 2030-01-31 18:00"
                ) from value_error
            when += ["AND", {"not_before": parsed}]

        return job, ktp_controller.background_jobs.WhenAdapter.validate_python(when)

    @on(Button.Pressed, "#create")
    def create(self) -> None:
        try:
            new_job = self.__get_new_job()
        except ValueError as value_error:
            self.query_one("#create-job-error", Static).update(str(value_error))
            return
        self.dismiss(new_job)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class _ConfirmScreen(ModalScreen[bool], ConnectionAware):
    """Asks whether to really send a command. Dismissed with True if
    so.
    """

    AUTO_FOCUS = "#cancel"

    BINDINGS: typing.ClassVar = [Binding("escape", "dismiss(False)", "Cancel")]

    DEFAULT_CSS = """
    _ConfirmScreen {
      align: center middle;
    }

    _ConfirmScreen .dialog {
      width: 64;
      height: auto;
      max-height: 100%;
      border: solid $accent;
      background: $surface;
      padding: 0 2;
    }

    _ConfirmScreen .dialog-buttons {
      height: auto;
      align: center middle;
      margin-top: 1;
    }

    _ConfirmScreen .dialog-buttons Button {
      margin: 0 1;
    }
    """

    def __init__(
        self,
        *,
        question: str,
        consequences: str,
        confirm_label: str,
        confirm_id: str,
    ) -> None:
        super().__init__()
        self.__question = question
        self.__consequences = consequences
        self.__confirm_label = confirm_label
        self.__confirm_id = confirm_id

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog", can_focus=False):
            yield Static(self.__question)
            yield Static(self.__consequences)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(
                    self.__confirm_label,
                    id=self.__confirm_id,
                    classes="confirm",
                    variant="error",
                )

    def on_mount(self) -> None:
        self.connection_changed()

    def connection_changed(self) -> None:
        for button in self.query(".confirm").results(Button):
            button.disabled = not _api_state(self).is_connected

    @on(Button.Pressed, ".confirm")
    def confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(False)


class DisableAutoControlScreen(_ConfirmScreen):
    """Asks whether to really disable auto control."""

    def __init__(self) -> None:
        super().__init__(
            question="Disable auto control?",
            consequences=(
                "Exam packages will no longer be prepared, started, stopped or "
                "archived automatically, and Exam-O-Matic cannot change the "
                "student access code."
            ),
            confirm_label="Disable",
            confirm_id="disable",
        )


class StopExamPackageScreen(_ConfirmScreen):
    """Asks whether to really stop the current exam package."""

    def __init__(self) -> None:
        super().__init__(
            question="Stop the current exam package?",
            consequences=(
                "The exams of all students who have not finished are ended. "
                "This cannot be undone."
            ),
            confirm_label="Stop",
            confirm_id="stop",
        )


# The name of an argument of set_exam_info(), its label, default and
# smallest allowed value.
_EXAM_INFO_FIELDS: tuple[tuple[str, str, int, int | None], ...] = (
    ("seconds_until_start", "Seconds until start", 30, None),
    ("duration_seconds", "Duration in seconds", 15 * 60, 1),
    ("lock_time_duration_seconds", "Lock time in seconds", 30, 1),
    ("number_of_duplicates", "Number of duplicates", 0, 0),
)


class ExamomaticMockScreen(ModalScreen[dict[str, typing.Any] | None]):
    """A form for scheduling an exam package in the Exam-O-Matic mock.
    Dismissed with the arguments of set_exam_info(), or with None if
    cancelled.
    """

    AUTO_FOCUS = "#cancel"

    BINDINGS: typing.ClassVar = [Binding("escape", "dismiss(None)", "Cancel")]

    DEFAULT_CSS = """
    ExamomaticMockScreen {
      align: center middle;
    }

    #examomatic-mock {
      width: 64;
      height: auto;
      max-height: 100%;
      border: solid $accent;
      background: $surface;
      padding: 0 2;
    }

    #examomatic-mock-error {
      color: $error;
    }

    #examomatic-mock-buttons {
      height: auto;
      align: center middle;
    }

    #examomatic-mock-buttons Button {
      margin: 0 1;
    }
    """

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="examomatic-mock", can_focus=False):
            yield Static("Exam-O-Matic Mock: schedule an exam package")
            yield Select(
                [
                    (title, title)
                    for title in ktp_controller.examomatic.mock.utils.get_available_exam_titles()
                ],
                allow_blank=False,
                id="exam_title",
            )
            for name, label, default, _minimum in _EXAM_INFO_FIELDS:
                yield Static(label)
                yield Input(str(default), type="integer", id=name)
            yield Static("Replaces everything scheduled in the mock.")
            yield Static(id="examomatic-mock-error", markup=False)
            with Horizontal(id="examomatic-mock-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Schedule", id="schedule", variant="primary")

    def __get_exam_info(self) -> dict[str, typing.Any]:
        """Raises ValueError if the form is not filled in correctly."""
        exam_info: dict[str, typing.Any] = {
            "exam_title": self.query_one("#exam_title", Select).value
        }
        for name, label, _default, minimum in _EXAM_INFO_FIELDS:
            try:
                value = int(self.query_one(f"#{name}", Input).value)
            except ValueError as value_error:
                raise ValueError(f"{label} must be a whole number") from value_error
            if minimum is not None and value < minimum:
                raise ValueError(f"{label} must be at least {minimum}")
            exam_info[name] = value
        return exam_info

    @on(Button.Pressed, "#schedule")
    def schedule(self) -> None:
        try:
            exam_info = self.__get_exam_info()
        except ValueError as value_error:
            self.query_one("#examomatic-mock-error", Static).update(str(value_error))
            return
        self.dismiss(exam_info)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class MainScreen(_ApiScreen, ConnectionAware):
    """The status."""

    AUTO_FOCUS = "#status"

    DEFAULT_CSS = """
    #status-age {
      width: 1fr;
      height: 1;
      margin-top: 1;
      text-align: center;
      color: $foreground 60%;
    }
    """

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(classes="api-error", markup=False)
        with VerticalScroll(id="status"):
            yield ktp_controller.tui.status.StatusCards()
            yield Static(id="status-age", markup=False)
        yield _ClockFooter()

    def on_mount(self) -> None:
        self.status_changed()

    def on_screen_resume(self) -> None:
        # The first resume can come before the widgets are there.
        if self.is_mounted:
            self.status_changed()

    def connection_changed(self) -> None:
        self.status_changed()

    # The times are relative to now, so they are redrawn also when
    # nothing new arrives.
    @on(_Clock.Ticked)
    def redraw_times(self) -> None:
        self.status_changed()

    @on(ktp_controller.tui.status.AutoControlSwitch.ChangeRequested)
    def change_auto_control(
        self, event: ktp_controller.tui.status.AutoControlSwitch.ChangeRequested
    ) -> None:
        if event.enable:
            self.__send_auto_control(True)
        else:
            self.app.push_screen(DisableAutoControlScreen(), self.__disable)

    def __disable(self, confirmed: bool | None) -> None:
        if confirmed:
            self.__send_auto_control(False)

    def __send_auto_control(self, enable: bool) -> None:
        # In a worker, so that a slow API does not freeze the screen.
        self.run_worker(self.__command_auto_control(enable))

    async def __command_auto_control(self, enable: bool) -> None:
        command = (
            ktp_controller.messages.Command.ENABLE_AUTO_CONTROL
            if enable
            else ktp_controller.messages.Command.DISABLE_AUTO_CONTROL
        )
        try:
            await ktp_controller.api.client.async_command(command)
        except httpx2.HTTPError as api_error:
            action = "Enabling" if enable else "Disabling"
            self.notify(
                f"{action} auto control failed: {error_detail(api_error)}",
                severity="error",
                markup=False,
            )

    @on(ktp_controller.tui.status.ExamPackageCommandRequested)
    def change_exam_package_state(
        self, event: ktp_controller.tui.status.ExamPackageCommandRequested
    ) -> None:
        command = event.command
        if command != ktp_controller.messages.Command.STOP_CURRENT_EXAM_PACKAGE:
            self.__send_exam_package_command(command)
            return

        def stop(confirmed: bool | None) -> None:
            if confirmed:
                self.__send_exam_package_command(command)

        self.app.push_screen(StopExamPackageScreen(), stop)

    def __send_exam_package_command(
        self, command: ktp_controller.messages.Command
    ) -> None:
        state = _api_state(self)
        # The button can be pressed again before it gets disabled.
        if state.is_exam_package_command_pending:
            return
        state.is_exam_package_command_pending = True
        self.status_changed()
        self.run_worker(self.__command_exam_package(state, command))

    async def __command_exam_package(
        self,
        state: ktp_controller.tui.connection.ApiState,
        command: ktp_controller.messages.Command,
    ) -> None:
        error = None
        try:
            command_uuid = await ktp_controller.api.client.async_command(command)
            result = await state.command_results.wait(command_uuid)
        except httpx2.HTTPError as api_error:
            error = error_detail(api_error)
        else:
            if not result.command_status.is_ok:
                error = result.error_message
        state.is_exam_package_command_pending = False
        self.status_changed()
        if error is not None:
            self.notify(
                f"{_EXAM_PACKAGE_ACTIONS[command]} the exam package failed: {error}",
                severity="error",
                markup=False,
            )

    def status_changed(self) -> None:
        state = _api_state(self)
        report = state.status_report
        # Until told otherwise, Agent is assumed to be connected.
        is_agent_connected = state.is_agent_connected is not False
        error = "" if is_agent_connected else _AGENT_NOT_CONNECTED_TEXT
        if state.is_connected is False:
            error = _NOT_CONNECTED_TEXT
            report = None
        # The widgets are removed before the timer is stopped when the
        # app is closing.
        for cards in self.query(ktp_controller.tui.status.StatusCards):
            try:
                cards.show(
                    report,
                    is_exam_package_command_pending=(
                        state.is_exam_package_command_pending
                    ),
                    is_agent_connected=is_agent_connected,
                )
            except ValueError as value_error:
                error = f"Invalid status from the API: {value_error}"
                cards.show(None)
                report = None
            self.show_api_error(error)
            self.__show_report_age(report)

    def __show_report_age(self, report: dict[str, typing.Any] | None) -> None:
        widget = self.query_one("#status-age", Static)
        widget.display = report is not None
        if report is not None:
            now = datetime.datetime.now(datetime.UTC)
            widget.update(ktp_controller.tui.status.format_report_age(report, now))


class JobsScreen(_PollingScreen):
    """The background jobs which are active or have finished within the
    last day, oldest first. Like the event log, the list follows changes
    when scrolled to the bottom, and otherwise stays where the reader
    left it.
    """

    AUTO_FOCUS = "#create-job-action"

    DEFAULT_CSS = """
    #jobs-header {
      height: 3;
      background: $panel;
      margin-bottom: 1;
    }

    /* The padding, as wide as the button, keeps the title centered. */
    #jobs-header .frame-title {
      padding-left: 16;
      margin-bottom: 0;
    }

    #create-job-action {
      width: 16;
    }

    #jobs {
      padding: 0 1;
    }

    /* At least as tall as the view, because the anchoring would
       otherwise push a shorter list to the bottom. */
    #job-rows {
      height: auto;
      min-height: 100%;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.__rows: dict[str, _JobRow] = {}

    def on_mount(self) -> None:
        # Keeps the list scrolled to the bottom until scrolled elsewhere.
        self.query_one("#jobs", VerticalScroll).anchor()

    @on(Button.Pressed, "#create-job-action")
    def ask_new_job(self) -> None:
        self.app.push_screen(CreateJobScreen(), self.__create_job)

    async def __create_job(self, new_job: _NewJob | None) -> None:
        if new_job is None:
            return
        try:
            await ktp_controller.api.client.create_background_job(*new_job)
        except httpx2.HTTPError as api_error:
            self.notify(
                f"Creating the job failed: {error_detail(api_error)}",
                severity="error",
                markup=False,
            )
        self.poll_now()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(classes="api-error", markup=False)
        with Vertical(classes="titled-frame"):
            with Horizontal(id="jobs-header"):
                yield Static(
                    "BACKGROUND JOBS OF THE LAST 24 HOURS", classes="frame-title"
                )
                yield Button(
                    "Create...",
                    id="create-job-action",
                    variant="primary",
                    disabled=not _api_state(self).is_connected,
                )
            with VerticalScroll(id="jobs"):
                yield Vertical(id="job-rows")
        yield _ClockFooter()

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
                await self.query_one("#job-rows").mount(self.__rows[job_uuid])

    async def handle_api_availability(self, is_available: bool) -> None:
        self.query_one("#create-job-action", Button).disabled = not is_available
        if not is_available:
            # What was shown might not be true anymore.
            await self.__remove_rows()

    async def clear(self) -> None:
        self.query_one("#create-job-action", Button).disabled = True
        await self.__remove_rows()

    async def __remove_rows(self) -> None:
        # One at a time, so that a cancellation leaves no removed rows.
        while self.__rows:
            await self.__rows.popitem()[1].remove()

    @on(Collapsible.Expanded)
    def stop_following(self) -> None:
        # Otherwise the growing list could scroll the job out of sight.
        self.query_one("#jobs", VerticalScroll).release_anchor()

    @on(Button.Pressed, "_JobRow Button")
    async def cancel_job(self, event: Button.Pressed) -> None:
        row = event.button.parent
        assert isinstance(row, _JobRow)
        try:
            await ktp_controller.api.client.cancel_background_job(row.job_uuid)
        except httpx2.HTTPError as api_error:
            self.notify(
                f"Cancelling failed: {error_detail(api_error)}",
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

    DEFAULT_CSS = """
    EventScreen Log {
      padding: 0 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.__shown_uuids: set[str] = set()

    def on_mount(self) -> None:
        # Keeps the log scrolled to the bottom until scrolled elsewhere.
        self.query_one(Log).anchor()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(classes="api-error", markup=False)
        with Vertical(classes="titled-frame"):
            yield Static("EVENTS", classes="frame-title")
            yield Log(auto_scroll=False)
        yield _ClockFooter()

    async def refresh_data(self) -> None:
        events = await ktp_controller.api.client.list_events(limit=_EVENT_LIMIT)

        lines = []
        # The API lists the newest events first.
        for event in reversed(events):
            if event["uuid"] not in self.__shown_uuids:
                self.__shown_uuids.add(event["uuid"])
                lines.append(_format_event(event))

        if lines:
            self.query_one(Log).write_lines(lines)

    async def clear(self) -> None:
        self.query_one(Log).clear()
        self.__shown_uuids.clear()
