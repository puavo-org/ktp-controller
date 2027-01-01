"""The status cards, which show what the landing page of the Web UI
shows.
"""

# Standard library imports
import datetime
import typing

# Third-party imports
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.selection import Selection
from textual.widget import Widget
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
    # What the value can be switched to.
    detail: str = ""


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


def _format_past_time(
    value: datetime.datetime, now: datetime.datetime
) -> tuple[str, str]:
    """The time, and how long ago it was."""
    seconds = max(0, -_seconds_until(value, now))
    return format_time(value), f"{_duration(seconds)} ago"


def _format_scheduled_time(
    value: datetime.datetime, now: datetime.datetime, *, past: str
) -> tuple[str, str]:
    """The time, and how it relates to now."""
    seconds = _seconds_until(value, now)
    if seconds < 0:
        relative = f"{_duration(-seconds)} {past}"
    else:
        relative = f"in {_duration(seconds)}"
    return format_time(value), relative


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
        started_at = format_time(info.started_at)
        started_ago = f"{_count(seconds, 'second')} ago"
    else:
        started_at, started_ago = _format_past_time(info.started_at, now)

    return _Content(
        [
            _Row("Version", info.version),
            _Row("Started at", started_at, info.started_severity, started_ago),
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
    expires_in = ""
    if info.cert_expires_at is not None:
        expires = format_time(info.cert_expires_at)
        if info.cert_expiring_soon:
            seconds = _seconds_until(info.cert_expires_at, now)
            if seconds <= 0:
                expires_in = "expired"
            elif seconds >= 86400:
                expires_in = f"{_count(seconds // 86400, 'day')} left"
            else:
                expires_in = f"{_count(seconds // 3600, 'hour')} left"

    return _Content(
        [
            _Row("Version", info.version),
            _Row("Name", info.server_name),
            _Row("Certificate expires", expires, info.severity, expires_in),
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

    started_at, started_ago = "???", ""
    if info.started_at is not None:
        started_at, started_ago = _format_past_time(info.started_at, now)

    free_disk_space = "???"
    if info.free_disk_space_stage is not None:
        free_disk_space = _DISK_SPACE_STAGE_LABELS[info.free_disk_space_stage]

    return _Content(
        [
            _Row("Version", version, detail=info.puavo_os_image_name or ""),
            _Row("Name", info.hostname or "???"),
            _Row("Started at", started_at, info.uptime_severity, started_ago),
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
    start_time, start_relative = format_time(info.scheduled_start_time), ""
    if info.started_at is None:
        start_time, start_relative = _format_scheduled_time(
            info.scheduled_start_time, now, past="late"
        )

    started_at, started_ago = "-", ""
    if info.started_at is not None:
        started_at, started_ago = _format_past_time(info.started_at, now)

    end_time, end_relative = _format_scheduled_time(
        info.scheduled_end_time, now, past="ago"
    )

    return _Content(
        [
            _Row("State", state, info.end_severity),
            _Row(
                "Scheduled start time",
                start_time,
                info.start_severity,
                start_relative,
            ),
            _Row("Started at", started_at, detail=started_ago),
            _Row("Scheduled end time", end_time, info.end_severity, end_relative),
        ],
        info.severity,
    )


def _next_exam_package_content(
    info: ktp_controller.wui.landing.schemas.NextExamPackageInfo | None,
    now: datetime.datetime,
) -> _Content:
    if info is None:
        return _NOT_AVAILABLE

    start_time, start_relative = _format_scheduled_time(
        info.start_time, now, past="late"
    )
    end_time, end_relative = _format_scheduled_time(info.end_time, now, past="ago")

    return _Content(
        [
            _Row(
                "Scheduled start time",
                start_time,
                info.start_severity,
                start_relative,
            ),
            _Row("Scheduled end time", end_time, info.end_severity, end_relative),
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


# A value has at most this many lines, such as a state and that it is
# overtime.
_VALUE_LINES = 2


class _Element(Static):
    """A label, a value or what follows a value."""

    # What separates this from the next one when both are copied.
    separator = "\n"

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        selected = super().get_selection(selection)
        # Alone it is copied without a separator.
        if selected is None or len(self.screen.selections) < 2:
            return selected
        return selected[0], self.separator


class _SwitchText(_Element):
    """A text which can be switched to another one, like a tooltip of
    the Web UI. It is underlined when there is another one.
    """

    # A click would leave the focus, and its highlight, behind. The
    # keyboard still moves the focus here.
    FOCUS_ON_CLICK = False

    BINDINGS: typing.ClassVar = [Binding("enter,space", "switch", "Switch text")]

    DEFAULT_CSS = """
    _SwitchText.-switchable {
      text-style: underline;
    }

    _SwitchText.-switchable:focus {
      text-style: underline reverse;
    }
    """

    def __init__(self, *, classes: str, id: str | None = None) -> None:
        super().__init__(classes=classes, id=id, markup=False)
        self.__text = ""
        self.__other_text = ""
        self.__style = ""
        # Kept when new texts are shown.
        self.__is_switched = False

    def show(self, text: str, other_text: str, style: str) -> None:
        self.__text = text
        self.__other_text = other_text
        self.__style = style
        self.can_focus = bool(other_text)
        self.set_class(bool(other_text), "-switchable")
        self.__redraw()

    def __redraw(self) -> None:
        text = self.__text
        if self.__is_switched and self.__other_text:
            text = self.__other_text
        self.update(Content.assemble((text, self.__style)))

    def action_switch(self) -> None:
        if self.__other_text:
            self.__is_switched = not self.__is_switched
            self.__redraw()

    def on_click(self, event: events.Click) -> None:
        # The second click of a double click switches back, so that the
        # double click selects the text which was shown before it. A
        # click which ends a drag has selected something.
        if event.chain == 2 or (event.chain == 1 and self.text_selection is None):
            self.action_switch()


class _Part(Horizontal):
    """A part of a row. It holds elements which are selected alone, so
    a double click beside them selects nothing.
    """

    def text_select_all(self) -> None:
        pass


class _RowView(_Part):
    """A label and its value. Each of them, and each line of the value,
    is an element of its own, which a double click selects.
    """

    DEFAULT_CSS = """
    _RowView,
    _RowView _Part {
      height: auto;
    }

    _RowView Static,
    _RowView .row-values,
    _RowView .row-values _Part {
      width: auto;
    }

    /* Without something beside them, long values are wrapped to the
    width of the card. */
    _RowView.-plain .row-values,
    _RowView.-plain .row-values _Part {
      width: 1fr;
    }

    _RowView.-plain .row-value {
      max-width: 100%;
    }

    _RowView .row-note {
      margin-left: 1;
    }
    """

    def __init__(
        self, label: str, *, extra: Widget | None = None, id: str | None = None
    ) -> None:
        value_id = None if id is None else f"{id}-value"
        label_id = None if id is None else f"{id}-label"
        self.__label = _Element(
            f"{label}:", classes="row-label", id=label_id, markup=False
        )
        # Only the first line can be switched.
        self.__first_value = _SwitchText(classes="row-value", id=value_id)
        values_of_lines = [
            self.__first_value,
            *(
                _Element(classes="row-value", markup=False)
                for _ in range(_VALUE_LINES - 1)
            ),
        ]
        self.__lines = [
            (value, _Element(classes="row-note", markup=False))
            for value in values_of_lines
        ]
        self.__line_parts = [_Part(value, note) for value, note in self.__lines]
        values = _Part(*self.__line_parts, classes="row-values")
        values.styles.layout = "vertical"
        super().__init__(
            self.__label,
            values,
            *([] if extra is None else [extra]),
            id=id,
            classes="-plain" if extra is None else None,
        )

    def set_label_width(self, width: int) -> None:
        self.__label.styles.width = width
        # Keeps the values aligned also in the copied text.
        self.__label.separator = " " * (width - len(str(self.__label.content)))

    def show(
        self,
        value: str,
        severity: ktp_controller.wui.schemas.Severity | None = None,
        *,
        note: str = "",
        detail: str = "",
    ) -> None:
        """Shows the value. The note follows its last line. A value with
        a detail can be switched to it.
        """
        style = "" if severity is None else _SEVERITY_STYLES[severity]
        if severity is not None:
            note = f"⚠ {note}".strip()

        lines = value.split("\n")
        for number, (value_widget, note_widget) in enumerate(self.__lines):
            is_used = number < len(lines)
            line_note = note if number == len(lines) - 1 else ""
            self.__line_parts[number].display = is_used
            line = lines[number] if is_used else ""
            if value_widget is self.__first_value:
                self.__first_value.show(line, detail, style)
            else:
                value_widget.update(Content.assemble((line, style)))
            note_widget.update(Content.assemble((line_note, style)))
            note_widget.display = bool(line_note)
            value_widget.separator = " " if line_note else "\n"


class _Card(Vertical):
    DEFAULT_CSS = """
    /* As tall as the tallest card of the row. */
    _Card {
      height: 100%;
    }

    _Card .card-unavailable,
    _Card _RowView {
      padding: 0 1;
    }
    """

    def __init__(self, title: str, labels: list[str], *, id: str) -> None:
        super().__init__(id=id, classes="titled-frame")
        self.__title = title
        self.rows = {label: self.make_row(label) for label in labels}
        # To align the values.
        width = max(len(label) for label in labels) + 2
        for row in self.rows.values():
            row.set_label_width(width)

    def make_row(self, label: str) -> _RowView:
        return _RowView(label)

    def compose(self) -> ComposeResult:
        yield Static(self.__title, classes="frame-title", markup=False)
        yield Static("Not available yet.", classes="card-unavailable", markup=False)
        yield from self.rows.values()

    def on_mount(self) -> None:
        self.__show_availability(False)

    def __show_availability(self, is_available: bool) -> None:
        self.query_one(".card-unavailable").display = not is_available
        for row in self.rows.values():
            row.display = is_available

    def show(self, content: _Content) -> None:
        # Assembled instead of using markup, which the values could
        # contain.
        title: Content = Content(self.__title)
        if content.severity is not None:
            title = Content.assemble(
                (f"{self.__title} ⚠", _SEVERITY_STYLES[content.severity])
            )
        self.query_one(".frame-title", Static).update(title)

        self.__show_availability(content.rows is not None)
        for row in content.rows or []:
            self.rows[row.label].show(row.value, row.severity, detail=row.detail)


class ExamPackageCommandRequested(Message):
    """The button of the current exam package was pressed."""

    def __init__(self, command: ktp_controller.messages.Command) -> None:
        super().__init__()
        self.command = command


class _ExamPackageCard(_Card):
    """Like other cards, but the first row, the state, has a button
    for changing it.
    """

    DEFAULT_CSS = """
    _ExamPackageCard Button {
      width: auto;
      min-width: 9;
      margin-left: 1;
    }
    """

    def __init__(self, title: str, labels: list[str], *, id: str) -> None:
        self.__command: ktp_controller.messages.Command | None = None
        self.__button = Button("", compact=True)
        super().__init__(title, labels, id=id)

    def make_row(self, label: str) -> _RowView:
        if label != "State":
            return super().make_row(label)
        return _RowView(label, extra=self.__button, id="exam-package-state")

    def show_exam_package(
        self,
        content: _Content,
        *,
        state: ktp_controller.api.exam.schemas.ScheduledExamPackageState | None,
        is_button_shown: bool,
        is_changeable: bool,
    ) -> None:
        self.show(content)
        if content.rows is None:
            self.__command = None
            return

        spec = _STATE_BUTTONS[state]
        self.__command = spec.command
        self.__button.label = spec.caption
        self.__button.display = is_button_shown
        self.__button.disabled = not is_changeable or spec.command is None

    @on(Button.Pressed)
    def request_command(self, event: Button.Pressed) -> None:
        event.stop()
        if self.__command is not None:
            self.post_message(ExamPackageCommandRequested(self.__command))


class _ControllerCard(_Card):
    """Like other cards, but auto control has a switch."""

    DEFAULT_CSS = """
    /* As wide as "Off ⚠", so that the switch stays put. */
    _ControllerCard #auto-control .row-values {
      min-width: 5;
    }

    _ControllerCard AutoControlSwitch {
      margin-left: 1;
    }

    /* The switch alone shows the focus too faintly. */
    _ControllerCard #auto-control-value.-switch-focused {
      text-style: reverse;
    }
    """

    def __init__(self, title: str, labels: list[str], *, id: str) -> None:
        self.__switch = AutoControlSwitch(id="auto-control-switch")
        super().__init__(title, labels, id=id)

    def make_row(self, label: str) -> _RowView:
        if label != _AUTO_CONTROL_LABEL:
            return super().make_row(label)
        return _RowView(label, extra=self.__switch, id="auto-control")

    # A :focus-within selector would leave the style on after the focus
    # has left, and would apply also to the other focusable widgets.
    def on_descendant_focus(self) -> None:
        self.__mark_switch_focused()

    def on_descendant_blur(self) -> None:
        self.__mark_switch_focused()

    # These arrive from different depths, not always in the order of
    # the events, so the switch itself is asked.
    def __mark_switch_focused(self) -> None:
        self.query_one("#auto-control-value").set_class(
            self.__switch.has_focus, "-switch-focused"
        )

    def show_controller(
        self,
        content: _Content,
        *,
        is_enabled: bool,
        is_stale: bool,
        is_agent_connected: bool,
    ) -> None:
        self.show(content)
        if content.rows is None:
            return

        self.__switch.show(is_enabled)
        self.__switch.disabled = is_stale or not is_agent_connected
        self.rows[_AUTO_CONTROL_LABEL].show(
            "On" if is_enabled else "Off",
            None if is_enabled else _Severity.WARNING,
            # A missing Agent is told about elsewhere, and explains this.
            note="(no recent status)" if is_stale and is_agent_connected else "",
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
        yield _ControllerCard(
            "CONTROLLER INFO",
            ["Version", "Started at", _AUTO_CONTROL_LABEL, "Idle"],
            id="controller-info",
        )
        yield _Card(
            "ABITTI2", ["Version", "Name", "Certificate expires"], id="abitti2-info"
        )
        yield _Card(
            "HOST SYSTEM",
            ["Version", "Name", "Started at", "Free disk space"],
            id="host-info",
        )
        yield _ExamPackageCard(
            "CURRENT EXAM PACKAGE",
            ["State", "Scheduled start time", "Started at", "Scheduled end time"],
            id="current-exam-package",
        )
        yield _Card(
            "NEXT EXAM PACKAGE",
            ["Scheduled start time", "Scheduled end time", "Locked"],
            id="next-exam-package",
        )

    def on_resize(self, event: events.Resize) -> None:
        columns = (event.size.width + _CARD_GUTTER) // (_CARD_MIN_WIDTH + _CARD_GUTTER)
        self.set_class(columns == 2, "-two-columns")
        self.set_class(columns >= 3, "-three-columns")

    def show(
        self,
        report: dict[str, typing.Any] | None,
        *,
        is_exam_package_command_pending: bool = False,
        is_agent_connected: bool = True,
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
            is_agent_connected=is_agent_connected,
        )
        exam_package_info = info.get_exam_package_info(report)
        self.query_one(_ExamPackageCard).show_exam_package(
            _current_exam_package_content(exam_package_info, now),
            state=None if exam_package_info is None else exam_package_info.state,
            # Auto control changes the state by itself.
            is_button_shown=(
                controller_info is not None
                and not controller_info.is_auto_control_enabled
            ),
            is_changeable=(
                is_agent_connected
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
                "next-exam-package",
                _next_exam_package_content(
                    info.get_next_exam_package_info(report), now
                ),
            ),
        ):
            self.query_one(f"#{card_id}", _Card).show(content)
