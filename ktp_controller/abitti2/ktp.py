"""Manage the local Abitti2 installation with the `ktp` command."""

# Standard library imports
import asyncio
import json
import logging
import os
import shutil
import tempfile
import typing

# Internal imports
import ktp_controller.pydantic

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "KtpError",
    "Versions",
    "Status",
    "get_versions",
    "get_status",
    "stop",
    "install",
    "start",
]


_QUERY_TIMEOUT_SEC = 60
_STOP_TIMEOUT_SEC = 10 * 60
_START_TIMEOUT_SEC = 15 * 60
_INSTALL_TIMEOUT_SEC = 2 * 60 * 60

_ERROR_OUTPUT_MAX_LENGTH = 1000


class KtpError(Exception):
    pass


class Versions(ktp_controller.pydantic.BaseModel):
    installed: str | None
    available: list[str]


class Status(ktp_controller.pydantic.BaseModel):
    state: str
    # None also when the images of the installed version are missing.
    installed: str | None


def _find_ktp() -> str:
    # The Agent runs under sudo in production, and sudo's PATH does
    # not include the user's own bin directory.
    user_path = os.path.expanduser("~/.local/bin")
    path = shutil.which("ktp") or shutil.which("ktp", path=user_path)
    if path is None:
        raise KtpError(
            f"ktp command is not available: not found in PATH or in {user_path}"
        )
    return path


def _read_tail(output_file: typing.IO[bytes]) -> str:
    output_file.seek(0)
    output = output_file.read().decode("utf-8", errors="replace").strip()
    return output[-_ERROR_OUTPUT_MAX_LENGTH:]


async def _run(*args: str, timeout_sec: int) -> tuple[int, bytes, str]:
    """Run ktp, return the exit code, the output and the tail of the errors."""
    command = " ".join(("ktp", *args))
    path = _find_ktp()

    _LOGGER.info("Running %r...", command)

    # Output goes to files instead of pipes: processes started by ktp
    # could keep pipes open, and then killing ktp would not be enough
    # to stop waiting.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            process = await asyncio.create_subprocess_exec(
                path,
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
            )
        except OSError as os_error:
            raise KtpError(f"failed to run {command!r}: {os_error}") from os_error

        try:
            returncode = await asyncio.wait_for(process.wait(), timeout=timeout_sec)
        except TimeoutError as timeout_error:
            raise KtpError(
                f"{command!r} timed out after {timeout_sec} seconds"
            ) from timeout_error
        finally:
            # Still running after a timeout or a cancellation.
            if process.returncode is None:
                process.kill()

        error_output = _read_tail(stderr) or _read_tail(stdout)
        stdout.seek(0)
        return returncode, stdout.read(), error_output


async def _change(*args: str, timeout_sec: int) -> None:
    returncode, _, error_output = await _run(*args, timeout_sec=timeout_sec)
    if returncode != 0:
        command = " ".join(("ktp", *args))
        raise KtpError(
            f"{command!r} failed with exit code {returncode}: {error_output}"
        )


async def _query(command: str) -> typing.Any:
    # The exit code is not checked if the output is valid: "ktp status"
    # exits with a non-zero code for example when the server is stopped.
    returncode, output, error_output = await _run(
        command, "--json", timeout_sec=_QUERY_TIMEOUT_SEC
    )
    try:
        return json.loads(output)
    except ValueError as value_error:
        raise KtpError(
            f"'ktp {command} --json' returned invalid JSON "
            f"(exit code {returncode}): {error_output}"
        ) from value_error


async def get_versions() -> Versions:
    data = await _query("versions")
    try:
        return Versions(
            installed=data["installed"] or None,
            available=[v["version"] for v in data["versions"]],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise KtpError(f"unexpected output of 'ktp versions --json': {data}") from error


async def get_status() -> Status:
    data = await _query("status")
    try:
        server = data["server"]
        return Status(
            state=server["state"],
            installed=(server.get("installedVersion") or None)
            if server.get("imagesPresent", True)
            else None,
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise KtpError(f"unexpected output of 'ktp status --json': {data}") from error


# --force: ktp refuses to make changes while Naksu2 is running, and
# KTP Controller keeps Naksu2 running.


async def stop() -> None:
    await _change("stop", "-y", "--force", timeout_sec=_STOP_TIMEOUT_SEC)


async def install(version: str) -> None:
    """Install the given version. Destroys all data of the current server."""
    await _change("install", "-y", "--force", version, timeout_sec=_INSTALL_TIMEOUT_SEC)


async def start() -> None:
    await _change("start", "-y", "--force", timeout_sec=_START_TIMEOUT_SEC)
