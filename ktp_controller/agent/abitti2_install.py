"""Install a version of Abitti2 without leaving Abitti2 broken.

Installing destroys all data of the server. Before anything is changed,
the current situation is recorded in a state file, which is removed
only after either the new or the old version is in place and Abitti2 is
running again (if it was running). As long as the file exists,
recover() keeps trying to get there.
"""

# Standard library imports
import asyncio
import contextlib
import logging
import os
import typing

# Internal imports
import ktp_controller.abitti2.ktp as ktp
import ktp_controller.agent.abitti2_recovery_events
import ktp_controller.agent.job_lock
import ktp_controller.pydantic
import ktp_controller.utils
from ktp_controller import DATADIR

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "Abitti2InstallError",
    "install",
    "is_in_progress",
    "is_pending",
    "recover",
    "wait_until_finished",
    "wait_until_started",
]


_STATE_FILEPATH = os.path.join(DATADIR, "abitti2-install-state.json")

_START_ATTEMPTS = 3
_START_RETRY_DELAY_SEC = 30

# The installation and the recovery must not run at the same time.
_LOCK = asyncio.Lock()

# Exactly one of these is set at any time. Two events, because one can
# only be waited to become set.
_STARTED = asyncio.Event()
_FINISHED = asyncio.Event()
_FINISHED.set()

_EVENTS = ktp_controller.agent.abitti2_recovery_events.RecoveryEvents()


class Abitti2InstallError(Exception):
    pass


class _State(ktp_controller.pydantic.BaseModel):
    old_version: str | None
    target_version: str
    was_running: bool


def _read_state() -> _State | None:
    try:
        with open(_STATE_FILEPATH, encoding="utf-8") as state_file:
            return _State.model_validate_json(state_file.read())
    except FileNotFoundError:
        return None


def _write_state(state: _State) -> None:
    with ktp_controller.utils.open_atomic_write(
        _STATE_FILEPATH, encoding="utf-8", do_makedirs=True
    ) as state_file:
        state_file.write(state.model_dump_json())


def _remove_state() -> None:
    os.remove(_STATE_FILEPATH)


def is_in_progress() -> bool:
    """Tell whether Abitti2 is being installed or recovered right now.

    Abitti2 cannot be expected to answer meanwhile.
    """
    return _STARTED.is_set()


def is_pending() -> bool:
    """Tell whether an installation is unfinished.

    True while installing, and after that until a failed or interrupted
    installation has been recovered. Abitti2 may be broken meanwhile.
    """
    return os.path.exists(_STATE_FILEPATH)


async def wait_until_started() -> None:
    await _STARTED.wait()


async def wait_until_finished() -> None:
    await _FINISHED.wait()


@contextlib.contextmanager
def _in_progress() -> typing.Iterator[None]:
    _FINISHED.clear()
    _STARTED.set()
    try:
        yield
    finally:
        _STARTED.clear()
        _FINISHED.set()


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.removeprefix("v").split("."))
    except ValueError:
        return ()


def _resolve_version(version: str, available: list[str]) -> str:
    if version == "latest" and available:
        return max(available, key=_version_key)
    if version in available:
        return version
    raise Abitti2InstallError(
        f"Abitti2 version {version!r} is not available. "
        f"Available versions: {', '.join(available) or 'none'}"
    )


async def _start() -> None:
    for attempt in range(1, _START_ATTEMPTS + 1):
        try:
            await ktp.start()
            return
        except ktp.KtpError:
            if attempt == _START_ATTEMPTS:
                raise
            _LOGGER.exception("Failed to start Abitti2, trying again.")
            await asyncio.sleep(_START_RETRY_DELAY_SEC)


async def _restore_running_state(*, was_running: bool) -> None:
    if was_running:
        await _start()
    elif (await ktp.get_status()).state != "stopped":
        await ktp.stop()


async def _roll_back(state: _State) -> None:
    if state.old_version is None:
        raise Abitti2InstallError("there is no previous version to restore")

    _LOGGER.warning("Restoring Abitti2 %s.", state.old_version)

    try:
        await ktp.stop()
    except ktp.KtpError:
        # A broken installation may not even stop. Installing over it
        # is still the best option.
        _LOGGER.exception("Failed to stop Abitti2 before restoring the old version.")

    await ktp.install(state.old_version)
    await _restore_running_state(was_running=state.was_running)


async def _repair(state: _State) -> None:
    with _in_progress():
        _LOGGER.warning("Recovering from an unfinished Abitti2 installation: %s", state)

        installed = (await ktp.get_status()).installed

        if installed not in (state.old_version, state.target_version):
            # With no previous version there is nothing to restore.
            if state.old_version is not None:
                await _roll_back(state)
        else:
            try:
                await _restore_running_state(was_running=state.was_running)
            except ktp.KtpError:
                # A failure to start the old version may be temporary, and
                # reinstalling it would destroy its data for nothing.
                if installed == state.old_version or state.old_version is None:
                    raise
                _LOGGER.exception("Failed to start Abitti2 %s.", installed)
                await _roll_back(state)

        _remove_state()
        _LOGGER.info("Recovered from the unfinished Abitti2 installation.")


async def _recover() -> None:
    """Recover, if there is something to recover from, and record events."""
    versions: dict[str, typing.Any] = {}
    try:
        state = _read_state()
        if state is None:
            _EVENTS.end()
            return
        versions = state.model_dump(include={"old_version", "target_version"})
        _EVENTS.started(versions)
        await _repair(state)
    except Exception as error:
        # Also when the state file cannot be read.
        _EVENTS.started(versions)
        _EVENTS.failed(versions, str(error) or type(error).__name__)
        raise
    _EVENTS.succeeded(versions)


async def recover() -> None:
    """Finish what an interrupted or failed install() left undone.

    Does nothing if there is nothing to recover from, or if KTP
    Controller is being shut down.
    """
    async with _LOCK:
        # Those which could not be sent earlier.
        _EVENTS.flush()

        # Do not take the job lock for nothing, holding it makes the
        # launcher refuse to shut down.
        if not is_pending():
            _EVENTS.end()
            return

        with ktp_controller.agent.job_lock.try_acquire() as is_locked:
            if is_locked:
                await _recover()


async def install(version: str) -> None:
    """Install the given version of Abitti2, or the latest one.

    Abitti2 is left running if it was running, and stopped otherwise.
    If the installation fails, the previous version is installed back.
    Does nothing if the version is already installed.
    """
    async with _LOCK:
        await _recover()

        versions = await ktp.get_versions()
        target_version = _resolve_version(version, versions.available)

        if target_version == versions.installed:
            _LOGGER.info("Abitti2 %s is already installed.", target_version)
            return

        state = _State(
            old_version=versions.installed,
            target_version=target_version,
            was_running=(
                versions.installed is not None
                and (await ktp.get_status()).state != "stopped"
            ),
        )
        _write_state(state)

        with _in_progress():
            try:
                await ktp.stop()
            except ktp.KtpError as stop_error:
                # Nothing has been destroyed yet, so there is no need to
                # install anything.
                await _restore_running_state(was_running=state.was_running)
                _remove_state()
                raise Abitti2InstallError(
                    f"failed to stop Abitti2, nothing was installed: {stop_error}"
                ) from stop_error

            try:
                await ktp.install(target_version)
                await _restore_running_state(was_running=state.was_running)
            except ktp.KtpError as install_error:
                failure = f"failed to install Abitti2 {target_version}: {install_error}"
                _LOGGER.error("%s", failure)
                try:
                    await _roll_back(state)
                except (ktp.KtpError, Abitti2InstallError) as rollback_error:
                    # The state file stays, recover() tries again.
                    raise Abitti2InstallError(
                        f"{failure}; restoring the previous version "
                        f"{state.old_version} failed too: {rollback_error}"
                    ) from install_error
                _remove_state()
                raise Abitti2InstallError(
                    f"{failure}; restored the previous version {state.old_version}"
                ) from install_error

            _remove_state()
            _LOGGER.info("Installed Abitti2 %s.", target_version)
