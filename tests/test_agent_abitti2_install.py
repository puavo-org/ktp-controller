import contextlib
import json

import pytest

import ktp_controller.abitti2.ktp as ktp
import ktp_controller.agent.abitti2_install as abitti2_install
import ktp_controller.agent.job_lock


class FakeKtp:
    """Stands in for ktp_controller.abitti2.ktp."""

    def __init__(self):
        self.installed = "v1.0.0"
        self.state = "running"
        self.calls = []
        # The calls made while an installation was reported to be in progress.
        self.calls_in_progress = []
        # Versions for which install or start fails.
        self.broken_installs = set()
        self.broken_starts = set()
        self.is_stop_broken = False

    def _record(self, call):
        self.calls.append(call)
        if abitti2_install.is_in_progress():
            self.calls_in_progress.append(call)

    async def get_versions(self):
        return ktp.Versions(
            installed=self.installed, available=["v1.10.0", "v1.9.0", "v1.0.0"]
        )

    async def get_status(self):
        return ktp.Status(state=self.state, installed=self.installed)

    async def stop(self):
        self._record("stop")
        if self.is_stop_broken:
            raise ktp.KtpError("stop failed")
        self.state = "stopped"

    async def install(self, version):
        self._record(f"install {version}")
        self.installed = None
        if version in self.broken_installs:
            raise ktp.KtpError("install failed")
        self.installed = version

    async def start(self):
        self._record("start")
        if self.installed is None or self.installed in self.broken_starts:
            raise ktp.KtpError("start failed")
        self.state = "running"


@pytest.fixture
def state_path(tmp_path, mocker):
    path = tmp_path / "data" / "state.json"
    mocker.patch.object(abitti2_install, "_STATE_FILEPATH", str(path))
    mocker.patch.object(abitti2_install, "_START_RETRY_DELAY_SEC", 0)
    mocker.patch.object(abitti2_install, "_EVENTS")
    return path


@pytest.fixture
def fake_ktp(state_path, mocker):
    fake = FakeKtp()
    for name in ("get_versions", "get_status", "stop", "install", "start"):
        mocker.patch.object(ktp, name, getattr(fake, name))
    return fake


def write_state(state_path, *, was_running=True):
    state_path.parent.mkdir()
    state_path.write_text(
        json.dumps(
            {
                "old_version": "v1.0.0",
                "target_version": "v1.9.0",
                "was_running": was_running,
            }
        )
    )


@pytest.mark.parametrize(
    ("version", "expected_version"), [("latest", "v1.10.0"), ("v1.9.0", "v1.9.0")]
)
@pytest.mark.anyio
async def test_install(fake_ktp, state_path, version, expected_version):
    await abitti2_install.install(version)

    assert fake_ktp.calls == ["stop", f"install {expected_version}", "start"]
    assert fake_ktp.state == "running"
    assert not state_path.exists()


@pytest.mark.anyio
async def test_install_leaves_stopped_server_stopped(fake_ktp):
    fake_ktp.state = "stopped"

    await abitti2_install.install("v1.9.0")

    assert fake_ktp.calls == ["stop", "install v1.9.0"]
    assert fake_ktp.state == "stopped"


@pytest.mark.anyio
async def test_install_of_installed_version_does_nothing(fake_ktp):
    await abitti2_install.install("v1.0.0")

    assert fake_ktp.calls == []


@pytest.mark.anyio
async def test_install_of_unavailable_version(fake_ktp):
    with pytest.raises(
        abitti2_install.Abitti2InstallError,
        match=r"Available versions: v1\.10\.0, v1\.9\.0, v1\.0\.0",
    ):
        await abitti2_install.install("v2.0.0")

    assert fake_ktp.calls == []


@pytest.mark.parametrize("broken", ["broken_installs", "broken_starts"])
@pytest.mark.anyio
async def test_install_restores_old_version(fake_ktp, state_path, broken):
    getattr(fake_ktp, broken).add("v1.9.0")

    with pytest.raises(
        abitti2_install.Abitti2InstallError,
        match=r"restored the previous version v1\.0\.0",
    ):
        await abitti2_install.install("v1.9.0")

    assert (fake_ktp.installed, fake_ktp.state) == ("v1.0.0", "running")
    assert not state_path.exists()


@pytest.mark.anyio
async def test_install_does_not_reinstall_when_stop_fails(fake_ktp, state_path):
    fake_ktp.is_stop_broken = True

    with pytest.raises(
        abitti2_install.Abitti2InstallError, match="nothing was installed"
    ):
        await abitti2_install.install("v1.9.0")

    assert fake_ktp.calls == ["stop", "start"]
    assert not state_path.exists()


@pytest.mark.anyio
async def test_failed_restoring_is_recovered_later(fake_ktp, state_path):
    fake_ktp.broken_installs.update({"v1.9.0", "v1.0.0"})

    with pytest.raises(abitti2_install.Abitti2InstallError, match="failed too"):
        await abitti2_install.install("v1.9.0")

    assert state_path.exists()
    assert abitti2_install.is_pending()
    assert not abitti2_install.is_in_progress()

    fake_ktp.broken_installs.clear()
    await abitti2_install.recover()

    assert not abitti2_install.is_pending()

    assert (fake_ktp.installed, fake_ktp.state) == ("v1.0.0", "running")
    assert not state_path.exists()


@pytest.mark.anyio
async def test_recover_without_state_file_does_nothing(fake_ktp):
    await abitti2_install.recover()

    assert fake_ktp.calls == []
    assert not abitti2_install.is_pending()


@pytest.mark.anyio
async def test_recover_without_state_file_does_not_take_job_lock(fake_ktp, mocker):
    try_acquire = mocker.patch("ktp_controller.agent.job_lock.try_acquire")

    await abitti2_install.recover()

    try_acquire.assert_not_called()


@pytest.mark.anyio
async def test_recover_does_nothing_when_job_lock_is_taken(fake_ktp, state_path):
    write_state(state_path)
    fake_ktp.state = "stopped"

    with ktp_controller.agent.job_lock.try_acquire():
        await abitti2_install.recover()

    assert fake_ktp.calls == []
    assert state_path.exists()


@pytest.mark.anyio
async def test_recover_holds_job_lock(fake_ktp, state_path, mocker):
    write_state(state_path)
    fake_ktp.state = "stopped"
    locked_during_start = []

    async def start():
        with ktp_controller.agent.job_lock.try_acquire() as is_locked:
            locked_during_start.append(not is_locked)

    mocker.patch.object(ktp, "start", start)

    await abitti2_install.recover()

    assert locked_during_start == [True]


@pytest.mark.parametrize("installed", ["v1.0.0", "v1.9.0"])
@pytest.mark.anyio
async def test_recover_starts_server(fake_ktp, state_path, installed):
    write_state(state_path)
    fake_ktp.installed = installed
    fake_ktp.state = "stopped"

    await abitti2_install.recover()

    assert fake_ktp.calls == ["start"]
    assert not state_path.exists()


@pytest.mark.anyio
async def test_recover_keeps_old_version_which_fails_to_start(fake_ktp, state_path):
    write_state(state_path)
    fake_ktp.state = "stopped"
    fake_ktp.broken_starts.add("v1.0.0")

    with pytest.raises(ktp.KtpError):
        await abitti2_install.recover()

    assert fake_ktp.calls == ["start", "start", "start"]
    assert state_path.exists()


@pytest.mark.anyio
async def test_recover_replaces_new_version_which_fails_to_start(fake_ktp, state_path):
    write_state(state_path)
    fake_ktp.installed = "v1.9.0"
    fake_ktp.state = "stopped"
    fake_ktp.broken_starts.add("v1.9.0")

    await abitti2_install.recover()

    assert (fake_ktp.installed, fake_ktp.state) == ("v1.0.0", "running")
    assert not state_path.exists()


@pytest.mark.parametrize("broken_installs", [set(), {"v1.9.0"}, {"v1.9.0", "v1.0.0"}])
@pytest.mark.anyio
async def test_install_is_in_progress_while_changing(fake_ktp, broken_installs):
    fake_ktp.broken_installs.update(broken_installs)

    with contextlib.suppress(abitti2_install.Abitti2InstallError):
        await abitti2_install.install("v1.9.0")

    assert fake_ktp.calls_in_progress == fake_ktp.calls
    assert not abitti2_install.is_in_progress()


@pytest.mark.anyio
async def test_recover_is_in_progress_while_changing(fake_ktp, state_path):
    write_state(state_path)
    fake_ktp.state = "stopped"
    fake_ktp.broken_starts.add("v1.0.0")

    with pytest.raises(ktp.KtpError):
        await abitti2_install.recover()

    assert fake_ktp.calls_in_progress == ["start", "start", "start"]
    # Not in progress between the attempts.
    assert not abitti2_install.is_in_progress()


@pytest.mark.parametrize("version", ["v1.0.0", "v2.0.0"])
@pytest.mark.anyio
async def test_install_with_nothing_to_do_is_never_in_progress(
    fake_ktp, mocker, version
):
    in_progress = mocker.spy(abitti2_install, "_in_progress")

    with contextlib.suppress(abitti2_install.Abitti2InstallError):
        await abitti2_install.install(version)

    in_progress.assert_not_called()


def _event_calls():
    return [call[0] for call in abitti2_install._EVENTS.method_calls]


_VERSIONS = {"old_version": "v1.0.0", "target_version": "v1.9.0"}


@pytest.mark.anyio
async def test_recover_records_success(fake_ktp, state_path):
    write_state(state_path)

    await abitti2_install.recover()

    assert _event_calls() == ["flush", "started", "succeeded"]
    abitti2_install._EVENTS.succeeded.assert_called_once_with(_VERSIONS)


@pytest.mark.anyio
async def test_recover_records_failure(fake_ktp, state_path):
    write_state(state_path)
    fake_ktp.state = "stopped"
    fake_ktp.broken_starts.add("v1.0.0")

    with pytest.raises(ktp.KtpError):
        await abitti2_install.recover()

    assert "succeeded" not in _event_calls()
    abitti2_install._EVENTS.failed.assert_called_once_with(_VERSIONS, "start failed")


@pytest.mark.anyio
async def test_recover_records_unreadable_state_file(fake_ktp, state_path):
    state_path.parent.mkdir()
    state_path.write_text("garbage")

    with pytest.raises(ValueError, match="Invalid JSON"):
        await abitti2_install.recover()

    assert _event_calls() == ["flush", "started", "failed"]


@pytest.mark.anyio
async def test_recover_without_state_file_ends_the_recovery(fake_ktp):
    await abitti2_install.recover()

    assert _event_calls() == ["flush", "end"]
