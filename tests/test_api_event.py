import datetime
import uuid

import pytest

import ktp_controller.api.system.routes as system_routes
import ktp_controller.messages
import ktp_controller.utils
from ktp_controller.api import models

from .utils import assert_response


def _list_events(client):
    response = client.post("/api/v1/event/list_events", json={})
    assert_response(response, expected_status_code=200)
    return list(reversed(response.json()))  # Oldest first.


def _send_command(client, command):
    return client.post("/api/v1/system/async_command", json={"command": command})


def test_command_and_its_result_are_logged(client, testdb, mocker):
    mocker.patch("ktp_controller.agent.utils.send_command_message", return_value=True)

    response = _send_command(client, "enable_auto_control")
    assert_response(response, expected_status_code=202)
    command_uuid = response.json()

    system_routes._record_command_result(
        testdb,
        ktp_controller.messages.CommandResultData(
            command_uuid=command_uuid,
            command_status=ktp_controller.messages.CommandStatus.ERROR,
            error_message="boom",
        ),
    )

    sent, finished = _list_events(client)
    assert sent["type"] == "command_sent"
    assert sent["data"] == {
        "command_uuid": command_uuid,
        "command": "enable_auto_control",
    }
    assert finished["type"] == "command_finished"
    assert finished["data"] == {
        "command_uuid": command_uuid,
        "command": "enable_auto_control",
        "command_status": "error",
        "error_message": "boom",
    }


def test_internal_signals_are_not_logged(client, testdb, mocker):
    mocker.patch("ktp_controller.agent.utils.send_command_message", return_value=True)

    response = _send_command(client, "create_status_report")
    assert_response(response, expected_status_code=202)

    assert _list_events(client) == []


def test_result_of_unlogged_command_is_not_logged(client, testdb):
    system_routes._record_command_result(
        testdb,
        ktp_controller.messages.CommandResultData(
            command_uuid=uuid.uuid4(),
            command_status=ktp_controller.messages.CommandStatus.OK,
        ),
    )

    assert _list_events(client) == []


def test_command_fails_when_no_agent_is_connected(client, testdb, mocker):
    mocker.patch("ktp_controller.agent.utils.send_command_message", return_value=False)

    response = _send_command(client, "enable_auto_control")
    assert_response(response, expected_status_code=503)

    assert [event["type"] for event in _list_events(client)] == [
        "command_sent",
        "command_undelivered",
    ]


@pytest.mark.parametrize(
    ("final_state", "last_error"), [("succeeded", None), ("failed", "boom")]
)
def test_background_job_transitions_are_logged(client, testdb, final_state, last_error):
    prefix = "/api/v1/background_job"

    response = client.post(
        f"{prefix}/create_job",
        json={
            "job": {"type": "noop"},
            "when": [{"idle": True}],
        },
    )
    uuid = response.json()["uuid"]
    client.post(f"{prefix}/mark_job_running", json={"uuid": uuid})
    client.post(f"{prefix}/requeue_stale_running_jobs")
    client.post(f"{prefix}/mark_job_running", json={"uuid": uuid})
    client.post(
        f"{prefix}/mark_job_finished",
        json={"uuid": uuid, "state": final_state, "last_error": last_error},
    )

    events = _list_events(client)
    assert [event["type"] for event in events] == [
        "background_job_created",
        "background_job_running",
        "background_job_requeued",
        "background_job_running",
        f"background_job_{final_state}",
    ]
    assert {event["data"]["job_uuid"] for event in events} == {uuid}
    assert events[-1]["data"] == {
        "job_uuid": uuid,
        "job_type": "noop",
        "last_error": last_error,
    }


def test_cancelled_background_job_is_logged(client, testdb):
    response = client.post(
        "/api/v1/background_job/create_job",
        json={"job": {"type": "noop"}, "when": [{"idle": True}]},
    )
    client.post(
        "/api/v1/background_job/cancel_job", json={"uuid": response.json()["uuid"]}
    )

    assert _list_events(client)[-1]["type"] == "background_job_cancelled"


def test_delete_old_events(client, testdb):
    utcnow = ktp_controller.utils.utcnow()
    for job_uuid, age_days in (("old", 31), ("new", 29)):
        testdb.add(
            models.Event(
                dbrow_created_at=utcnow - datetime.timedelta(days=age_days),
                type="command_sent",
                data={"job_uuid": job_uuid},
            )
        )
    testdb.commit()

    response = client.post(
        "/api/v1/event/delete_old_events", json={"older_than_days": 30}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == 1
    assert [event["data"]["job_uuid"] for event in _list_events(client)] == ["new"]


def test_responses_identify_by_uuid_and_never_expose_dbid(client, testdb):
    job = client.post(
        "/api/v1/background_job/create_job",
        json={"job": {"type": "noop"}, "when": [{"idle": True}]},
    ).json()
    jobs = client.post("/api/v1/background_job/list_jobs", json={}).json()
    events = _list_events(client)

    for item in [job, *jobs, *events]:
        assert uuid.UUID(item["uuid"])
        assert "dbid" not in item
    assert events[0]["uuid"] != job["uuid"]
    assert events[0]["data"]["job_uuid"] == job["uuid"]


@pytest.mark.parametrize(
    "event_type",
    [
        "abitti2_recovery_started",
        "abitti2_recovery_succeeded",
        "abitti2_recovery_failed",
    ],
)
def test_recovery_event_can_be_recorded(client, testdb, event_type):
    data = {"old_version": "v1.0.0", "target_version": "v1.9.0"}

    response = client.post(
        "/api/v1/event/record_event", json={"type": event_type, "data": data}
    )

    assert_response(response, expected_status_code=200)
    (event,) = _list_events(client)
    assert (event["type"], event["data"]) == (event_type, data)


def test_other_events_cannot_be_recorded(client, testdb):
    response = client.post(
        "/api/v1/event/record_event", json={"type": "command_sent", "data": {}}
    )

    assert_response(response, expected_status_code=422)
    assert _list_events(client) == []
