"""Queries to the terminal emulator the TUI is run in. They have to be
done before the TUI starts, which then reads everything the terminal
sends.
"""

# Standard library imports
import os
import re
import select
import termios
import time
import tty

__all__ = [
    "is_background_light",
]


# OSC 11 asks for the background color. Not all terminals know it, but
# practically all of them answer to the request of device attributes
# which follows it, in order. So there is no need to wait for the
# timeout with a terminal which does not tell its background color.
_QUERY = b"\x1b]11;?\x07\x1b[c"

_DEVICE_ATTRIBUTES = re.compile(rb"\x1b\[\?[0-9;]*c")

_BACKGROUND_COLOR = re.compile(
    rb"\x1b\]11;rgba?:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})"
)


def _read_reply(fd: int, timeout: float) -> bytes:
    deadline = time.monotonic() + timeout
    reply = b""
    while not _DEVICE_ATTRIBUTES.search(reply):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            break
        data = os.read(fd, 1024)
        if not data:
            break
        reply += data
    return reply


def _query(fd: int, timeout: float) -> bytes:
    attributes = termios.tcgetattr(fd)
    try:
        # The reply must be readable without a newline, and it must not
        # be echoed.
        tty.setcbreak(fd, termios.TCSANOW)
        os.write(fd, _QUERY)
        return _read_reply(fd, timeout)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, attributes)


def is_background_light(path: str = "/dev/tty", timeout: float = 1.0) -> bool | None:
    """Tells whether the background color of the terminal is light. None
    means that it could not be found out.
    """
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return None
    try:
        reply = _query(fd, timeout)
    except (OSError, termios.error):
        return None
    finally:
        os.close(fd)

    match = _BACKGROUND_COLOR.search(reply)
    if match is None:
        return None
    # A channel has as many hex digits as the terminal likes to give.
    red, green, blue = (
        int(channel, 16) / ((1 << 4 * len(channel)) - 1) for channel in match.groups()
    )
    # The perceived luminance.
    return 0.299 * red + 0.587 * green + 0.114 * blue > 0.5
