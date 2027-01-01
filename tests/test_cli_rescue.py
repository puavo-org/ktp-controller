import pytest

import ktp_controller.cli.rescue as rescue


class _Recorder:
    """Records, in order, which of the patched steps run() actually
    called, and lets a test control what each one returns.
    """

    def __init__(self):
        self.calls: list[str] = []
        self.return_values: dict[str, object] = {
            "confirm": True,
            "get_current": None,
            "delete_packages": [],
            "delete_exam_files": 0,
            "delete_exam_package_files": 0,
        }

    def __call__(self, name):
        def _side_effect(*args, **kwargs):
            self.calls.append(name)
            return self.return_values.get(name)

        return _side_effect


@pytest.fixture
def recorder():
    return _Recorder()


@pytest.fixture
def patched_rescue(mocker, recorder):
    mocker.patch.object(rescue, "_confirm", side_effect=recorder("confirm"))
    mocker.patch.object(
        rescue, "_stop_manager_processes", side_effect=recorder("stop_managers")
    )
    mocker.patch.object(
        rescue,
        "_create_session_maker",
        side_effect=recorder("create_session_maker"),
    )
    mocker.patch.object(
        rescue,
        "_get_current_exam_package_external_id_and_state",
        side_effect=recorder("get_current"),
    )
    mocker.patch.object(
        rescue,
        "_delete_current_and_next_exam_packages",
        side_effect=recorder("delete_packages"),
    )
    mocker.patch(
        "ktp_controller.agent.answers.download_answers_file",
        side_effect=recorder("download"),
    )
    mocker.patch(
        "ktp_controller.agent.answers.upload_answers_file",
        side_effect=recorder("upload"),
    )
    mocker.patch("ktp_controller.abitti2.client.reset", side_effect=recorder("reset"))
    mocker.patch(
        "ktp_controller.agent.files.delete_exam_files",
        side_effect=recorder("delete_exam_files"),
    )
    mocker.patch(
        "ktp_controller.agent.files.delete_exam_package_files",
        side_effect=recorder("delete_exam_package_files"),
    )
    mocker.patch.object(
        rescue, "_shutdown_supervisord", side_effect=recorder("shutdown_supervisord")
    )

    return recorder


@pytest.mark.anyio
async def test_run_declining_confirmation_does_nothing(patched_rescue):
    patched_rescue.return_values["confirm"] = False

    await rescue.run()

    assert patched_rescue.calls == ["confirm"]


@pytest.mark.anyio
async def test_run_skips_download_and_upload_when_no_current_exam_package(
    patched_rescue,
):
    patched_rescue.return_values["get_current"] = None

    await rescue.run()

    assert patched_rescue.calls == [
        "confirm",
        "stop_managers",
        "create_session_maker",
        "get_current",
        "create_session_maker",
        "delete_packages",
        "reset",
        "delete_exam_files",
        "delete_exam_package_files",
        "shutdown_supervisord",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("state", [None, "ready", "archived"])
async def test_run_skips_download_and_upload_for_non_downloadable_states(
    patched_rescue, state
):
    patched_rescue.return_values["get_current"] = ("exam-package-1", state)

    await rescue.run()

    assert patched_rescue.calls == [
        "confirm",
        "stop_managers",
        "create_session_maker",
        "get_current",
        "create_session_maker",
        "delete_packages",
        "reset",
        "delete_exam_files",
        "delete_exam_package_files",
        "shutdown_supervisord",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("state", ["running", "stopping", "stopped"])
async def test_run_downloads_uploads_and_deletes_in_order_for_downloadable_states(
    patched_rescue, state
):
    patched_rescue.return_values["get_current"] = ("exam-package-1", state)
    patched_rescue.return_values["download"] = ("/tmp/answers.meb", "sha256")

    await rescue.run()

    assert patched_rescue.calls == [
        "confirm",
        "stop_managers",
        "create_session_maker",
        "get_current",
        "download",
        "upload",
        "create_session_maker",
        "delete_packages",
        "reset",
        "delete_exam_files",
        "delete_exam_package_files",
        "shutdown_supervisord",
    ]


@pytest.mark.anyio
async def test_run_deletes_exam_packages_even_if_download_fails(patched_rescue, mocker):
    patched_rescue.return_values["get_current"] = ("exam-package-1", "running")
    mocker.patch(
        "ktp_controller.agent.answers.download_answers_file",
        side_effect=RuntimeError("download failed"),
    )

    await rescue.run()

    assert "upload" not in patched_rescue.calls
    assert "delete_packages" in patched_rescue.calls


def test_stop_manager_processes_requires_supervisor_conf_env_var(monkeypatch):
    monkeypatch.delenv("_KTPC_SUPERVISOR_CONF", raising=False)

    with pytest.raises(RuntimeError, match="_KTPC_SUPERVISOR_CONF"):
        rescue._stop_manager_processes()
