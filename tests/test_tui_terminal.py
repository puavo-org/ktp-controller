# Standard library imports
import os
import pty
import select
import termios
import threading
import time

# Third-party imports
import pytest

# Internal imports
import ktp_controller.tui.terminal

_DEVICE_ATTRIBUTES = b"\x1b[?65;1;9c"


def _color_reply(color, terminator=b"\x07"):
    return b"\x1b]11;" + color + terminator


class _FakeTerminal:
    """The other end of a pseudo terminal, which answers to a query."""

    def __init__(self):
        self.__master, self.__slave = pty.openpty()
        self.path = os.ttyname(self.__slave)
        self.query = b""
        self.__thread: threading.Thread | None = None

    def answer_with(self, reply):
        self.__thread = threading.Thread(target=self.__answer, args=(reply,))
        self.__thread.start()

    def __answer(self, reply):
        # Gives up in the end, so that a failing test does not hang.
        while not self.query.endswith(b"\x1b[c"):
            if not select.select([self.__master], [], [], 5)[0]:
                return
            self.query += os.read(self.__master, 1024)
        os.write(self.__master, reply)

    def attributes(self):
        return termios.tcgetattr(self.__slave)

    def close(self):
        if self.__thread is not None:
            self.__thread.join()
        os.close(self.__master)
        os.close(self.__slave)


@pytest.fixture
def terminal():
    fake_terminal = _FakeTerminal()
    yield fake_terminal
    fake_terminal.close()


@pytest.mark.parametrize(
    ("color", "is_light"),
    [
        (b"rgb:ffff/ffff/ffff", True),
        (b"rgb:0000/0000/0000", False),
        # Solarized light and dark.
        (b"rgb:fdfd/f6f6/e3e3", True),
        (b"rgb:0000/2b2b/3636", False),
        # Fewer digits per channel.
        (b"rgb:f/f/f", True),
        (b"rgb:30/0a/24", False),
        (b"rgba:FFFF/FFFF/DDDD/FFFF", True),
        # Green looks lighter than blue.
        (b"rgb:0000/ffff/0000", True),
        (b"rgb:0000/0000/ffff", False),
    ],
)
def test_background_color_is_classified(terminal, color, is_light):
    terminal.answer_with(_color_reply(color) + _DEVICE_ATTRIBUTES)

    assert ktp_controller.tui.terminal.is_background_light(terminal.path) is is_light
    assert terminal.query == b"\x1b]11;?\x07\x1b[c"


def test_reply_terminated_with_string_terminator(terminal):
    terminal.answer_with(
        _color_reply(b"rgb:ffff/ffff/ffff", b"\x1b\\") + _DEVICE_ATTRIBUTES
    )

    assert ktp_controller.tui.terminal.is_background_light(terminal.path) is True


@pytest.mark.parametrize(
    "reply",
    [
        # A terminal which does not know the query.
        _DEVICE_ATTRIBUTES,
        _color_reply(b"#ffffff") + _DEVICE_ATTRIBUTES,
    ],
)
def test_no_background_color_in_the_reply(terminal, reply):
    terminal.answer_with(reply)
    started_at = time.monotonic()

    assert (
        ktp_controller.tui.terminal.is_background_light(terminal.path, timeout=5)
        is None
    )
    # The device attributes end the wait.
    assert time.monotonic() - started_at < 4


def test_silent_terminal_is_not_waited_for_longer_than_the_timeout(terminal):
    started_at = time.monotonic()

    assert (
        ktp_controller.tui.terminal.is_background_light(terminal.path, timeout=0.2)
        is None
    )
    assert 0.2 <= time.monotonic() - started_at < 4


def test_terminal_attributes_are_restored(terminal):
    attributes = terminal.attributes()
    terminal.answer_with(_DEVICE_ATTRIBUTES)

    ktp_controller.tui.terminal.is_background_light(terminal.path)

    assert terminal.attributes() == attributes


@pytest.mark.parametrize("path", ["/dev/null", "/nonexistent/tty"])
def test_without_a_terminal(path):
    assert ktp_controller.tui.terminal.is_background_light(path) is None
