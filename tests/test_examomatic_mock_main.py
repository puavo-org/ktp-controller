# Standard library imports
import datetime

# Third-party imports
import fastapi.testclient
import pytest

# Internal imports
import ktp_controller.examomatic.mock.main
import ktp_controller.utils

_APP = ktp_controller.examomatic.mock.main.APP
_PARAMS = {"domain": "integration.test", "hostname": "some-host", "id": 2}


@pytest.fixture
def client():
    state = dict(_APP.state._state)
    with fastapi.testclient.TestClient(_APP) as test_client:
        yield test_client
    _APP.state._state.clear()
    _APP.state._state.update(state)


def _schedule(client, *, seconds_until_start, lock_time_duration_seconds):
    start_time = ktp_controller.utils.utcnow() + datetime.timedelta(
        seconds=seconds_until_start
    )
    response = client.post(
        "/mock/set_exam_info",
        params=_PARAMS,
        json={
            "exam_title": "Integraatiotestikoe1",
            "start_time": start_time.isoformat(),
            "duration_seconds": 60,
            "lock_time_duration_seconds": lock_time_duration_seconds,
        },
    )
    assert response.status_code == 200


def _is_locked(client):
    response = client.get("/v2/schedules/exam_packages", params=_PARAMS)
    assert response.status_code == 200
    (package,) = response.json()["packages"].values()
    return package["locked"]


def test_refresh_exams_is_sent_when_the_exam_package_gets_locked(client):
    with client.websocket_connect(
        "/servers/ers_connection?domain=integration.test&hostname=some-host&id=2"
    ) as websock:
        _schedule(client, seconds_until_start=4, lock_time_duration_seconds=2)

        scheduled_message = websock.receive_json()
        assert scheduled_message["type"] == "refresh_exams"
        assert not _is_locked(client)

        locked_message = websock.receive_json()
        assert locked_message["type"] == "refresh_exams"
        assert locked_message["id"] != scheduled_message["id"]
        assert _is_locked(client)

        # Only the scheduling is counted.
        for message in (scheduled_message, locked_message):
            websock.send_json({"type": "ack", "id": message["id"]})
        websock.send_json({"type": "ping"})
        assert websock.receive_json()["type"] == "pong"

    state = client.post("/mock/get_state", params=_PARAMS, json={}).json()
    assert state["refresh_exams_count"] == state["ack_count"] == 1


def test_no_locking_is_pending_for_an_already_locked_exam_package(client):
    _schedule(client, seconds_until_start=30, lock_time_duration_seconds=30)

    assert _APP.state.pending_lock_time is None
    assert _is_locked(client)
