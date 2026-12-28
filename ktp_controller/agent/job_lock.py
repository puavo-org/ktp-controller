"""Keep background jobs from starting while KTP Controller is shut down.

The Agent holds the lock while it runs a background job or recovers an
Abitti2 installation. The launcher (aux/launcher) holds it while it
shuts KTP Controller down.
"""

# Standard library imports
import contextlib
import fcntl
import os
import typing

# Internal imports
from ktp_controller import WORKDIR

__all__ = [
    "try_acquire",
]


# The launcher uses the same file, relative to the working directory.
_FILEPATH = os.path.join(WORKDIR, "background-job.lock")


@contextlib.contextmanager
def try_acquire() -> typing.Iterator[bool]:
    """Take the lock, if it is free. Tell whether it was taken."""
    with open(_FILEPATH, "ab") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
