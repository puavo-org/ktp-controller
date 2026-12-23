import asyncio
import os

import pytest

import ktp_controller.abitti2.ktp as ktp


@pytest.fixture
def fake_ktp(tmp_path, monkeypatch):
    """Replace ktp with a shell script which records its arguments."""
    bin_path = tmp_path / "bin"
    bin_path.mkdir()
    args_path = tmp_path / "args"
    monkeypatch.setenv("PATH", f"{bin_path}{os.pathsep}{os.environ['PATH']}")

    def write(body):
        script = bin_path / "ktp"
        script.write_text(f'#!/bin/sh\necho "$@" >>"{args_path}"\n{body}\n')
        script.chmod(0o755)
        return args_path

    return write


@pytest.mark.anyio
async def test_get_versions(fake_ktp):
    args_path = fake_ktp(
        'echo \'{"installed": "v1.0.0", "versions": '
        '[{"version": "v1.1.0"}, {"version": "v1.0.0"}]}\''
    )

    assert await ktp.get_versions() == ktp.Versions(
        installed="v1.0.0", available=["v1.1.0", "v1.0.0"]
    )
    assert args_path.read_text() == "versions --json\n"


@pytest.mark.parametrize(
    ("images_present", "installed"), [("true", "v1.0.0"), ("false", None)]
)
@pytest.mark.anyio
async def test_get_status_accepts_non_zero_exit_code(
    fake_ktp, images_present, installed
):
    fake_ktp(
        'echo \'{"server": {"state": "stopped", "installedVersion": "v1.0.0", '
        f'"imagesPresent": {images_present}}}}}\'\nexit 4'
    )

    assert await ktp.get_status() == ktp.Status(state="stopped", installed=installed)


@pytest.mark.parametrize(
    ("function", "args", "expected_args"),
    [
        (ktp.stop, (), "stop -y --force\n"),
        (ktp.install, ("v1.0.0",), "install -y --force v1.0.0\n"),
        (ktp.start, (), "start -y --force\n"),
    ],
)
@pytest.mark.anyio
async def test_changes(fake_ktp, function, args, expected_args):
    args_path = fake_ktp("")

    await function(*args)

    assert args_path.read_text() == expected_args


@pytest.mark.anyio
async def test_failure_includes_error_output(fake_ktp):
    fake_ktp("echo disk full >&2\nexit 1")

    with pytest.raises(ktp.KtpError, match="exit code 1: disk full"):
        await ktp.start()


@pytest.mark.parametrize(
    ("body", "expected_error"),
    [
        ("echo oops >&2\nexit 2", r"invalid JSON \(exit code 2\): oops"),
        ("echo '{}'", "unexpected output"),
    ],
)
@pytest.mark.anyio
async def test_bad_query_output(fake_ktp, body, expected_error):
    fake_ktp(body)

    with pytest.raises(ktp.KtpError, match=expected_error):
        await ktp.get_versions()


@pytest.mark.anyio
async def test_missing_ktp(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))

    with pytest.raises(ktp.KtpError, match="ktp command is not available"):
        await ktp.stop()


@pytest.mark.anyio
async def test_ktp_is_found_in_users_bin_directory(tmp_path, monkeypatch):
    bin_path = tmp_path / ".local" / "bin"
    bin_path.mkdir(parents=True)
    script = bin_path / "ktp"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))

    await ktp.stop()


@pytest.mark.anyio
async def test_timeout_kills_ktp(fake_ktp, mocker):
    fake_ktp("exec sleep 60")
    mocker.patch.object(ktp, "_STOP_TIMEOUT_SEC", 0.1)
    spawn_spy = mocker.spy(asyncio, "create_subprocess_exec")

    with pytest.raises(ktp.KtpError, match="timed out"):
        await ktp.stop()

    assert await spawn_spy.spy_return.wait() != 0
