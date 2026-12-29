"""Terminal user interface for super admins, i.e. for admins who have
full access to the host running KTP Controller.
"""

# Standard library imports
import asyncio
import contextlib
import logging
import typing

# Third-party imports
import httpx2
from textual.app import App
from textual.binding import Binding
from textual.screen import ModalScreen

# Internal imports
import ktp_controller.api.client
import ktp_controller.messages
import ktp_controller.tui.connection
import ktp_controller.tui.screens

__all__ = [
    "KtpTuiApp",
    "run",
]


class KtpTuiApp(App[None]):
    TITLE = "KTP Controller"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: typing.ClassVar = [
        Binding("q", "quit", "Quit"),
        Binding("m", "switch_mode('main')", "Main"),
        Binding("e", "switch_mode('events')", "Events"),
        Binding("j", "switch_mode('jobs')", "Jobs"),
    ]
    MODES: typing.ClassVar = {
        "main": ktp_controller.tui.screens.MainScreen,
        "events": ktp_controller.tui.screens.EventScreen,
        "jobs": ktp_controller.tui.screens.JobsScreen,
    }
    DEFAULT_MODE = "main"

    def __init__(self) -> None:
        super().__init__()
        self.api_state = ktp_controller.tui.connection.ApiState()
        # Set when the upcoming exam packages have to be queried.
        self.__are_upcoming_exam_packages_outdated = asyncio.Event()

    def on_mount(self) -> None:
        self.run_worker(
            ktp_controller.tui.connection.listen(
                on_connected=self.__handle_connected,
                on_status_report=self.__handle_status_report,
                on_command_result=self.__handle_command_result,
                on_disconnected=self.__handle_disconnected,
            )
        )

    def __handle_connected(self) -> None:
        self.api_state.is_connected = True
        self.__are_upcoming_exam_packages_outdated.set()
        self.run_worker(
            self.__query_upcoming_exam_packages, group="status", exclusive=True
        )
        self.__show_connection()

    def __handle_status_report(self, status_report: dict[str, typing.Any]) -> None:
        self.api_state.status_report = status_report
        # They might have changed along with the status.
        self.__are_upcoming_exam_packages_outdated.set()
        self.__show_status()

    def __handle_command_result(
        self, result: ktp_controller.messages.CommandResultData
    ) -> None:
        self.api_state.command_results.add(result)

    def __handle_disconnected(self) -> None:
        self.workers.cancel_group(self, "status")
        self.api_state.command_results.close()
        # What was known might not be true anymore.
        self.api_state = ktp_controller.tui.connection.ApiState(is_connected=False)
        self.__show_connection()

    async def __query_upcoming_exam_packages(self) -> typing.NoReturn:
        """The status report comes over the websocket, but the upcoming
        exam packages are not in it.
        """
        while True:
            await self.__are_upcoming_exam_packages_outdated.wait()
            self.__are_upcoming_exam_packages_outdated.clear()
            state = self.api_state
            try:
                state.upcoming_exam_packages = (
                    await ktp_controller.api.client.get_upcoming_exam_packages()
                )
                state.status_error = ""
            except (httpx2.HTTPError, ValueError) as api_error:
                state.status_error = f"API unreachable: {api_error}"
            self.__show_status()

    def __show_connection(self) -> None:
        # The screens of other modes catch up when they are resumed.
        for screen in self.screen_stack:
            if isinstance(screen, ktp_controller.tui.screens.ConnectionAware):
                screen.connection_changed()

    def __show_status(self) -> None:
        for screen in self.screen_stack:
            if isinstance(screen, ktp_controller.tui.screens.MainScreen):
                screen.status_changed()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # A modal has to be closed before leaving its screen.
        return not (action == "switch_mode" and isinstance(self.screen, ModalScreen))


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
        app.run()

    return app.return_code or 0
