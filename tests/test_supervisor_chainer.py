import itertools
import threading

import pytest

import ktp_controller.supervisor_chainer.main


@pytest.fixture(autouse=True)
def _chain_result_cwd(tmp_path, monkeypatch):
    # _Chainer.run() writes a "chain_result" file into the current
    # directory as a side effect; keep that out of the repo.
    monkeypatch.chdir(tmp_path)


def _event(name, state):
    return ktp_controller.supervisor_chainer.main.Event(
        name="PROCESS_STATE",
        proc=ktp_controller.supervisor_chainer.main._Proc(name=name, state=state),
    )


def _run_with_timeout(chainer, timeout):
    result_holder: dict[str, str] = {}

    def _run():
        result_holder["result"] = chainer.run()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=timeout)

    assert not thread.is_alive(), "chain did not finish within the timeout"

    return result_holder["result"]


def test_run_aborts_instead_of_hanging_when_a_process_never_reaches_running(mocker):
    # A process (e.g. redis, if its port is already taken) can go
    # straight to FATAL without ever reaching RUNNING, and stay there.
    # Before the fix, run() ignored every event for a process that had
    # never been running, so it looped forever waiting for a "running"
    # event that would never come.
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main, "_supervisorctl", return_value=True
    )
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main,
        "_read_event",
        side_effect=itertools.chain(
            [
                _event(
                    "redis",
                    ktp_controller.supervisor_chainer.main._ProcStateStarting(),
                )
            ],
            itertools.repeat(
                _event(
                    "redis", ktp_controller.supervisor_chainer.main._ProcStateFatal()
                )
            ),
        ),
    )

    chainer = ktp_controller.supervisor_chainer.main._Chainer(
        "conf.ini", ["redis", "SHUTDOWN"]
    )

    result = _run_with_timeout(chainer, timeout=2)

    assert result == "fail"


def test_run_aborts_instead_of_hanging_when_a_start_request_is_rejected(mocker):
    # supervisord rejects a "start" request outright (e.g. ERROR "no such
    # file" when the program's command isn't found on PATH) without ever
    # emitting a process state event for that process. Before the fix,
    # run() ignored the rejection and looped forever waiting for an event
    # that would never come.
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main,
        "_supervisorctl",
        return_value=False,
    )
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main,
        "_read_event",
        side_effect=[
            _event("redis", ktp_controller.supervisor_chainer.main._ProcStateRunning()),
        ],
    )

    chainer = ktp_controller.supervisor_chainer.main._Chainer(
        "conf.ini", ["redis", "migratedb", "SHUTDOWN"]
    )

    result = _run_with_timeout(chainer, timeout=2)

    assert result == "fail"


def test_run_starts_next_process_and_waits_for_a_waited_process_to_exit(mocker):
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main, "_supervisorctl", return_value=True
    )
    mocker.patch.object(
        ktp_controller.supervisor_chainer.main,
        "_read_event",
        side_effect=[
            _event("redis", ktp_controller.supervisor_chainer.main._ProcStateRunning()),
            _event(
                "migratedb", ktp_controller.supervisor_chainer.main._ProcStateStarting()
            ),
            _event(
                "migratedb", ktp_controller.supervisor_chainer.main._ProcStateRunning()
            ),
            _event(
                "migratedb",
                ktp_controller.supervisor_chainer.main._ProcStateExited(
                    is_expected=True
                ),
            ),
        ],
    )

    chainer = ktp_controller.supervisor_chainer.main._Chainer(
        "conf.ini", ["redis", "migratedb", "WAIT", "SHUTDOWN"]
    )

    result = _run_with_timeout(chainer, timeout=2)

    assert result == "ok"
