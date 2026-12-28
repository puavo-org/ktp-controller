"""Terminal user interface for super admins, i.e. for admins who have
full access to the host running KTP Controller.
"""

# Standard library imports
import asyncio
import contextlib
import logging
import typing

# Third-party imports
from textual.app import App
from textual.binding import Binding
from textual.screen import ModalScreen

# Internal imports
import ktp_controller.cli.rescue
import ktp_controller.tui.screens

__all__ = [
    "KtpTuiApp",
    "run",
]


class KtpTuiApp(App[str]):
    TITLE = "KTP Controller"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: typing.ClassVar = [
        Binding("q", "quit", "Quit"),
        Binding("m", "switch_mode('main')", "Main"),
        Binding("e", "switch_mode('events')", "Events"),
        Binding("b", "switch_mode('jobs')", "Jobs"),
        # The footer lists the bindings of a screen before these, so the
        # screen specific ones are here too, after the global ones.
        Binding("R", "ask_rescue", "Rescue"),
    ]
    MODES: typing.ClassVar = {
        "main": ktp_controller.tui.screens.MainScreen,
        "events": ktp_controller.tui.screens.EventScreen,
        "jobs": ktp_controller.tui.screens.JobsScreen,
    }
    DEFAULT_MODE = "main"

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "ask_rescue":
            return isinstance(self.screen, ktp_controller.tui.screens.MainScreen)
        # A modal has to be closed before leaving its screen.
        return not (action == "switch_mode" and isinstance(self.screen, ModalScreen))

    def action_ask_rescue(self) -> None:
        assert isinstance(self.screen, ktp_controller.tui.screens.MainScreen)
        self.screen.ask_rescue()


@contextlib.contextmanager
def _logging_silenced() -> typing.Iterator[None]:
    """Detaches the log handlers for the duration of the context,
    because anything they wrote to the terminal would garble the TUI.
    """
    root_logger = logging.getLogger()
    handlers = root_logger.handlers
    root_logger.handlers = [logging.NullHandler()]
    try:
        yield
    finally:
        root_logger.handlers = handlers


def run() -> int:
    app = KtpTuiApp()
    with _logging_silenced():
        result = app.run()

    # Run only after the TUI has released the terminal, which rescue
    # reports its progress to.
    if result == ktp_controller.tui.screens.RESCUE_REQUESTED:
        asyncio.run(ktp_controller.cli.rescue.run(confirmed=True))

    return app.return_code or 0
