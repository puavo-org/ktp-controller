"""The status cards, which show what the landing page of the Web UI
shows.
"""

# Standard library imports
import datetime
import textwrap
import typing

# Third-party imports
from textual import events, on
from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.widgets import Button, Static, Switch

# Internal imports
import ktp_controller.api.exam.schemas
import ktp_controller.messages
import ktp_controller.wui.landing.info
import ktp_controller.wui.landing.schemas
import ktp_controller.wui.schemas

__all__ = [
    "AutoControlSwitch",
    "ExamPackageCommandRequested",
    "StatusCards",
    "format_report_age",
    "format_time",
]


# The narrowest card which shows its values without wrapping them, and
# the space between two cards.
_CARD_MIN_WIDTH = 48
_CARD_GUTTER = 1

# Long image names are folded to this width.
_IMAGE_NAME_WIDTH = 28

# The agent reports at least every 30 seconds, so this old a report
# means that reports are no longer arriving.
_STALE_REPORT_AGE = datetime.timedelta(seconds=35)

# The row of the controller card which has a switch.
_AUTO_CONTROL_LABEL = "Auto control"

_Severity = ktp_controller.wui.schemas.Severity

# Theme colors, so that they are readable with any theme.
_SEVERITY_STYLES = {
    _Severity.WARNING: "$text-warning",
    _Severity.ERROR: "$text-error",
}

_DISK_SPACE_STAGE_LABELS = {
    ktp_controller.wui.landing.schemas.DiskSpaceStage.PLENTY: "Plenty",
    ktp_controller.wui.landing.schemas.DiskSpaceStage.MODERATE: "Moderate",
    ktp_controller.wui.landing.schemas.DiskSpaceStage.LOW: "Low",
    ktp_controller.wui.landing.schemas.DiskSpaceStage.CRITICAL: "Critical",
}


class _Row(typing.NamedTuple):
    label: str
    value: str
    severity: ktp_controller.wui.schemas.Severity | None = None


class _Content(typing.NamedTuple):
    # None means that there is nothing to show.
    rows: list[_Row] | None
    severity: ktp_controller.wui.schemas.Severity | None = None


_NOT_AVAILABLE = _Content(None)

_Command = ktp_controller.messages.Command
_ExamPackageState = ktp_controller.api.exam.schemas.ScheduledExamPackageState


class _StateButtonSpec(typing.NamedTuple):
    caption: str
    # None means that there is nothing to do by hand.
    command: ktp_controller.messages.Command | None


# The button of the current exam package, by its state.
_STATE_BUTTONS = {
    None: _StateButtonSpec("prepare", _Command.PREPARE_CURRENT_EXAM_PACKAGE),
    _ExamPackageState.READY: _StateButtonSpec(
        "start", _Command.START_CURRENT_EXAM_PACKAGE
    ),
    _ExamPackageState.RUNNING: _StateButtonSpec(
        "stop", _Command.STOP_CURRENT_EXAM_PACKAGE
    ),
    _ExamPackageState.STOPPING: _StateButtonSpec("stop", None),
    _ExamPackageState.STOPPED: _StateButtonSpec(
        "archive", _Command.ARCHIVE_CURRENT_EXAM_PACKAGE
    ),
    _ExamPackageState.ARCHIVED: _StateButtonSpec("archive", None),
}


def format_time(value: datetime.datetime) -> str:
    """The time in the local time of the host."""
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _count(number: int, unit: str) -> str:
    return f"{number} {unit}" if number == 1 else f"{number} {unit}s"


def _duration(seconds: int) -> str:
    """In whole minutes, hours or days, like in the Web UI."""
    if seconds < 3600:
        return _count(seconds // 60, "minute")
    if seconds < 86400:
        return _count(seconds // 3600, "hour")
    return _count(seconds // 86400, "day")


def _seconds_until(value: datetime.datetime, now: datetime.datetime) -> int:
    return round((value - now).total_seconds())


def _format_past_time(value: datetime.datetime, now: datetime.datetime) -> str:
    seconds = max(0, -_seconds_until(value, now))
    return f"{format_time(value)}\n({_duration(seconds)} ago)"


def _format_scheduled_time(
    value: datetime.datetime, now: datetime.datetime, *, past: str
) -> str:
    seconds = _seconds_until(value, now)
    if seconds < 0:
        relative = f"{_duration(-seconds)} {past}"
    else:
        relative = f"in {_duration(seconds)}"
    return f"{format_time(value)}\n({relative})"


def format_report_age(report: dict[str, typing.Any], now: datetime.datetime) -> str:
    """Tells how old the information of a status report is."""
    created_at = datetime.datetime.fromisoformat(report["created_at"])
    seconds = max(0, -_seconds_until(created_at, now))
    return f"Status received {_count(seconds, 'second')} ago"


def _yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def _is_stale(report: dict[str, typing.Any], now: datetime.datetime) -> bool:
    created_at = datetime.datetime.fromisoformat(report["created_at"])
    return now - created_at >= _STALE_REPORT_AGE


def _controller_content(
    info: ktp_controller.wui.landing.schemas.ControllerInfo | None,
    now: datetime.datetime,
) -> _Content:
    if info is None:
        return _NOT_AVAILABLE

    if info.started_severity is not None:
        # Shown in seconds, unlike the other times.
        seconds = max(0, -_seconds_until(info.started_at, now))
        started_at = (
            f"{format_time(info.started_at)}\n({_count(seconds, 'second')} ago)"
        )
    else:
        started_at = _format_past_time(info.started_at, now)

    return _Content(
        [
            _Row("Version", info.version),
            _Row("Started at", started_at, info.started_severity),
            _Row(_AUTO_CONTROL_LABEL, "On" if info.is_auto_control_enabled else "Off"),
            _Row("Idle", _yes_no(info.is_idle)),
        ],
        info.severity,
    )


def _abitti2_content(
    info: ktp_controller.wui.landing.schemas.Abitti2Info | None,
    now: datetime.datetime,
) -> _Content:
    if info is None or not info.version or not info.server_name:
        return _NOT_AVAILABLE

    expires = "???"
    if info.cert_expires_at is not None:
        expires = format_time(info.cert_expires_at)
        if info.cert_expiring_soon:
            seconds = _seconds_until(info.cert_expires_at, now)
            if seconds <= 0:
                expires += "\n(expired)"
            elif seconds >= 86400:
                expires += f"\n({_count(seconds // 86400, 'day')} left)"
            else:
                expires += f"\n({_count(seconds // 3600, 'hour')} left)"

    return _Content(
        [
            _Row("Version", info.version),
            _Row("Name", info.server_name),
            _Row("Certificate expires", expires, info.severity),
        ],
        info.severity,
    )


def _host_content(
    info: ktp_controller.wui.landing.schemas.HostInfo | None,
    now: datetime.datetime,
) -> _Content:
    if info is None:
        return _NOT_AVAILABLE

    version = info.puavo_os_image_release or "???"
    if info.puavo_os_image_name:
        image_name = textwrap.fill(info.puavo_os_image_name, _IMAGE_NAME_WIDTH)
        version += f"\n{image_name}"

    started_at = "???"
    if info.started_at is not None:
        started_at = _format_past_time(info.started_at, now)

    free_disk_space = "???"
    if info.free_disk_space_stage is not None:
        free_disk_space = _DISK_SPACE_STAGE_LABELS[info.free_disk_space_stage]

    return _Content(
        [
            _Row("Version", version),
            _Row("Name", info.hostname or "???"),
            _Row("Started at", started_at, info.uptime_severity),
            _Row("Free disk space", free_disk_space, info.disk_space_severity),
        ],
        info.severity,
    )


def _current_exam_package_content(
    info: ktp_controller.wui.landing.schemas.ExamPackageInfo | None,
    now: datetime.datetime,
) -> _Content:
    if info is None:
        return _NOT_AVAILABLE

    state = "???" if info.state is None else info.state.value.capitalize()
    if info.end_severity:
        # On a line of its own, to leave room for the button.
        state += "\n(overtime)"

    # Once started, being late is not worth telling anymore.
    start_time = format_time(info.scheduled_start_time)
    if info.started_at is None:
        start_time = _format_scheduled_time(info.scheduled_start_time, now, past="late")

    started_at = "-"
    if info.started_at is not None:
        started_at = _format_past_time(info.started_at, now)

    return _Content(
        [
            _Row("State", state, info.end_severity),
            _Row("Scheduled start time", start_time, info.start_severity),
            _Row("Started at", started_at),
            _Row(
                "Scheduled end time",
                _format_scheduled_time(info.scheduled_end_time, now, past="ago"),
                info.end_severity,
            ),
        ],
        info.severity,
    )


def _upcoming_exam_package_content(
    info: ktp_controller.wui.landing.schemas.UpcomingExamPackageInfo | None,
    now: datetime.datetime,
) -> _Content:
    if info is None:
        return _NOT_AVAILABLE

    return _Content(
        [
            _Row(
                "Scheduled start time",
                _format_scheduled_time(info.start_time, now, past="late"),
                info.start_severity,
            ),
            _Row(
                "Scheduled end time",
                _format_scheduled_time(info.end_time, now, past="ago"),
                info.end_severity,
            ),
            _Row("Locked", _yes_no(info.locked)),
        ],
        info.severity,
    )


class AutoControlSwitch(Switch):
    """Shows whether auto control is enabled. Toggling only requests a
    change: the value is what the agent has last reported.
    """

    # A click would leave the focus, and its highlight of the state
    # text, behind. The keyboard still moves the focus here.
    FOCUS_ON_CLICK = False

    DEFAULT_CSS = """
    AutoControlSwitch {
      border: none;
      height: 1;
      padding: 0;
    }

    AutoControlSwitch:focus {
      border: none;
      background-tint: $foreground 20%;
    }

    /* With an id, these override the colors which Textual sets for each
    theme and state. */
    AutoControlSwitch#auto-control-switch > .switch--slider {
      color: $warning;
      background: $foreground 30%;
    }

    AutoControlSwitch#auto-control-switch:hover > .switch--slider {
      color: $warning-lighten-1;
    }

    AutoControlSwitch#auto-control-switch.-on > .switch--slider {
      color: $success;
    }

    AutoControlSwitch#auto-control-switch.-on:hover > .switch--slider {
      color: $success-lighten-1;
    }
    """

    class ChangeRequested(Message):
        def __init__(self, enable: bool) -> None:
            super().__init__()
            self.enable = enable

    def toggle(self) -> typing.Self:
        # Clicking and pressing Enter or Space all end up here.
        self.post_message(self.ChangeRequested(not self.value))
        return self

    def show(self, value: bool) -> None:
        with self.prevent(Switch.Changed):
            self.value = value


class _Card(Vertical):
    DEFAULT_CSS = """
    /* As tall as the tallest card of the row. */
    _Card {
      height: 100%;
    }

    _Card .card-body,
    _Card .card-body-rest {
      padding: 0 1;
    }
    """

    def __init__(self, title: str, *, id: str) -> None:
        super().__init__(id=id, classes="titled-frame")
        self.__title = title

    def compose(self) -> ComposeResult:
        yield Static(self.__title, classes="frame-title", markup=False)
        yield Static("Not available yet.", classes="card-body", markup=False)

    def show(self, content: _Content) -> None:
        # Assembled instead of using markup, which the values could
        # contain.
        title: Content = Content(self.__title)
        if content.severity is not None:
            title = Content.assemble(
                (f"{self.__title} ⚠", _SEVERITY_STYLES[content.severity])
            )
        self.query_one(".frame-title", Static).update(title)

        self._show_rows(content.rows)

    def _show_rows(self, rows: list[_Row] | None) -> None:
        body = self.query_one(".card-body", Static)
        if rows is None:
            body.update("Not available yet.")
            return
        body.update(_format_rows(rows, _values_column(rows)))


def _values_column(rows: list[_Row]) -> int:
    # Padded to the width of the longest label, to align the values.
    return max(len(row.label) for row in rows) + 2


def _format_rows(rows: list[_Row], width: int) -> Content:
    lines = []
    for row in rows:
        # A value of several lines stays in its own column.
        value = row.value.replace("\n", "\n" + " " * width)
        lines.append(
            Content.assemble(
                f"{row.label}:".ljust(width), _styled_value(value, row.severity)
            )
        )
    return Content("\n").join(lines)


def _styled_value(
    value: str, severity: ktp_controller.wui.schemas.Severity | None
) -> Content:
    if severity is None:
        return Content(value)
    return Content.assemble((f"{value} ⚠", _SEVERITY_STYLES[severity]))


class ExamPackageCommandRequested(Message):
    """The button of the current exam package was pressed."""

    def __init__(self, command: ktp_controller.messages.Command) -> None:
        super().__init__()
        self.command = command


class _ExamPackageCard(_Card):
    """Like other cards, but the first row, the state, has a button
    for changing it. The other rows are in a body of their own.
    """

    DEFAULT_CSS = """
    _ExamPackageCard #exam-package-state {
      height: auto;
      padding: 0 1;
    }

    _ExamPackageCard #exam-package-state Static {
      width: auto;
    }

    _ExamPackageCard #exam-package-state Button {
      width: auto;
      min-width: 9;
      margin-left: 1;
    }
    """

    def __init__(self, title: str, *, id: str) -> None:
        super().__init__(title, id=id)
        self.__command: ktp_controller.messages.Command | None = None

    def compose(self) -> ComposeResult:
        yield from super().compose()
        with Horizontal(id="exam-package-state"):
            yield Static(id="exam-package-state-label", markup=False)
            yield Static(id="exam-package-state-value", markup=False)
            yield Button("", compact=True)
        yield Static(classes="card-body-rest", markup=False)

    def on_mount(self) -> None:
        self.__show_state_row(False)

    def __show_state_row(self, show: bool) -> None:
        self.query_one("#exam-package-state").display = show
        self.query_one(".card-body-rest").display = show
        self.query_one(".card-body").display = not show

    def show_exam_package(
        self,
        content: _Content,
        *,
        state: ktp_controller.api.exam.schemas.ScheduledExamPackageState | None,
        is_changeable: bool,
    ) -> None:
        """The first of the rows has to be that of the state."""
        self.show(content)
        self.__show_state_row(content.rows is not None)
        if content.rows is None:
            self.__command = None
            return

        width = _values_column(content.rows)
        state_row, *rows = content.rows
        self.query_one("#exam-package-state-label", Static).update(
            f"{state_row.label}:".ljust(width)
        )
        self.query_one("#exam-package-state-value", Static).update(
            _styled_value(state_row.value, state_row.severity)
        )
        spec = _STATE_BUTTONS[state]
        self.__command = spec.command
        button = self.query_one(Button)
        button.label = spec.caption
        button.disabled = not is_changeable or spec.command is None
        self.query_one(".card-body-rest", Static).update(_format_rows(rows, width))

    @on(Button.Pressed)
    def request_command(self, event: Button.Pressed) -> None:
        event.stop()
        if self.__command is not None:
            self.post_message(ExamPackageCommandRequested(self.__command))


class _ControllerCard(_Card):
    """Like other cards, but auto control has a switch. The rows after
    it are in a body of their own.
    """

    DEFAULT_CSS = """
    _ControllerCard #auto-control {
      height: 1;
      padding: 0 1;
    }

    _ControllerCard #auto-control Static {
      width: auto;
    }

    /* As wide as "Off ⚠", so that the switch stays put. */
    _ControllerCard #auto-control-state {
      min-width: 5;
    }

    _ControllerCard AutoControlSwitch {
      margin-left: 1;
    }

    /* The switch alone shows the focus too faintly. */
    _ControllerCard #auto-control-state.-switch-focused {
      text-style: reverse;
    }
    """

    def compose(self) -> ComposeResult:
        yield from super().compose()
        with Horizontal(id="auto-control"):
            yield Static(id="auto-control-label", markup=False)
            yield Static(id="auto-control-state", markup=False)
            yield AutoControlSwitch(id="auto-control-switch")
        yield Static(classes="card-body-rest", markup=False)

    def on_mount(self) -> None:
        self.__show_switch_row(False)

    # A :focus-within selector would leave the style on after the focus
    # has left. The switch is the only widget here which takes focus.
    def on_descendant_focus(self) -> None:
        self.__mark_switch_focused(True)

    def on_descendant_blur(self) -> None:
        self.__mark_switch_focused(False)

    def __mark_switch_focused(self, focused: bool) -> None:
        self.query_one("#auto-control-state").set_class(focused, "-switch-focused")

    def __show_switch_row(self, show: bool) -> None:
        self.query_one("#auto-control").display = show
        self.query_one(".card-body-rest").display = show

    def show_controller(
        self, content: _Content, *, is_enabled: bool, is_stale: bool
    ) -> None:
        self.show(content)
        self.__show_switch_row(content.rows is not None)
        if content.rows is None:
            return

        width = _values_column(content.rows)
        self.query_one("#auto-control-label", Static).update(
            f"{_AUTO_CONTROL_LABEL}:".ljust(width)
        )
        switch = self.query_one(AutoControlSwitch)
        switch.show(is_enabled)
        switch.disabled = is_stale
        state = Content("On")
        if not is_enabled:
            state = Content.assemble(("Off ⚠", _SEVERITY_STYLES[_Severity.WARNING]))
        if is_stale:
            state = Content.assemble(state, " (no recent status)")
        self.query_one("#auto-control-state", Static).update(state)

        index = [row.label for row in content.rows].index(_AUTO_CONTROL_LABEL)
        self.query_one(".card-body", Static).update(
            _format_rows(content.rows[:index], width)
        )
        self.query_one(".card-body-rest", Static).update(
            _format_rows(content.rows[index + 1 :], width)
        )


class StatusCards(Container):
    """The cards, side by side if there is room for it."""

    DEFAULT_CSS = """
    StatusCards {
      layout: grid;
      grid-size: 1;
      grid-rows: auto;
      grid-gutter: 0 1;
      height: auto;
    }

    StatusCards.-two-columns {
      grid-size: 2;
    }

    StatusCards.-three-columns {
      grid-size: 3;
    }
    """

    def compose(self) -> ComposeResult:
        yield _ControllerCard("CONTROLLER INFO", id="controller-info")
        yield _Card("ABITTI2", id="abitti2-info")
        yield _Card("HOST SYSTEM", id="host-info")
        yield _ExamPackageCard("CURRENT EXAM PACKAGE", id="current-exam-package")
        yield _Card("UPCOMING EXAM PACKAGE", id="upcoming-exam-package")

    def on_resize(self, event: events.Resize) -> None:
        columns = (event.size.width + _CARD_GUTTER) // (_CARD_MIN_WIDTH + _CARD_GUTTER)
        self.set_class(columns == 2, "-two-columns")
        self.set_class(columns >= 3, "-three-columns")

    def show(
        self,
        report: dict[str, typing.Any] | None,
        *,
        is_exam_package_command_pending: bool = False,
    ) -> None:
        now = datetime.datetime.now(datetime.UTC)
        info = ktp_controller.wui.landing.info
        controller_info = info.get_controller_info(report)
        is_stale = report is not None and _is_stale(report, now)
        self.query_one(_ControllerCard).show_controller(
            _controller_content(controller_info, now),
            is_enabled=(
                controller_info is not None and controller_info.is_auto_control_enabled
            ),
            is_stale=is_stale,
        )
        exam_package_info = info.get_exam_package_info(report)
        self.query_one(_ExamPackageCard).show_exam_package(
            _current_exam_package_content(exam_package_info, now),
            state=None if exam_package_info is None else exam_package_info.state,
            is_changeable=(
                controller_info is not None
                and not controller_info.is_auto_control_enabled
                and not is_stale
                and not is_exam_package_command_pending
            ),
        )
        for card_id, content in (
            (
                "abitti2-info",
                _abitti2_content(info.get_abitti2_info(report, now), now),
            ),
            ("host-info", _host_content(info.get_host_info(report), now)),
            (
                "upcoming-exam-package",
                _upcoming_exam_package_content(
                    info.get_upcoming_exam_package_info(report), now
                ),
            ),
        ):
            self.query_one(f"#{card_id}", _Card).show(content)
