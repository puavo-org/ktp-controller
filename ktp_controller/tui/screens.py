# Third-party imports
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Footer, Header

__all__ = [
    "EventScreen",
    "MainScreen",
]


class MainScreen(Screen[None]):
    def compose(self) -> ComposeResult:
        yield Header()
        yield Footer()


class EventScreen(Screen[None]):
    def compose(self) -> ComposeResult:
        yield Header()
        yield Footer()
