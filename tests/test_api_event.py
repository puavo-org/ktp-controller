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


def _send_command(client, command, **params):
    return client.post(
        "/api/v1/system/async_command", json={"command": command}, params=params
    )


def test_command_and_its_result_are_logged(client, testdb, mocker):
    mocker.patch("ktp_controller.agent.utils.send_command_message", return_value=True)

    response = _send_command(client, "enable_auto_control", created_by="alice")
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
    assert (sent["type"], sent["subject_id"], sent["actor"]) == (
        "command_sent",
        command_uuid,
        "alice",
    )
    assert sent["data"] == {"command": "enable_auto_control"}
    assert (finished["type"], finished["subject_id"]) == (
        "command_finished",
        command_uuid,
    )
    assert finished["data"] == {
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
def test_scheduled_task_transitions_are_logged(client, testdb, final_state, last_error):
    prefix = "/api/v1/scheduled_task"

    response = client.post(
        f"{prefix}/create_task",
        json={
            "payload": {"type": "noop"},
            "trigger": {"kind": "when_idle"},
            "created_by": "alice",
        },
    )
    uuid = response.json()["uuid"]
    client.post(f"{prefix}/mark_task_running", json={"uuid": uuid})
    client.post(f"{prefix}/requeue_stale_running_tasks")
    client.post(f"{prefix}/mark_task_running", json={"uuid": uuid})
    client.post(
        f"{prefix}/mark_task_finished",
        json={"uuid": uuid, "state": final_state, "last_error": last_error},
    )

    events = _list_events(client)
    assert [event["type"] for event in events] == [
        "scheduled_task_created",
        "scheduled_task_running",
        "scheduled_task_requeued",
        "scheduled_task_running",
        f"scheduled_task_{final_state}",
    ]
    assert {event["subject_id"] for event in events} == {uuid}
    assert events[0]["actor"] == "alice"
    assert events[-1]["data"] == {"task_type": "noop", "last_error": last_error}


def test_cancelled_scheduled_task_is_logged(client, testdb):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    )
    client.post(
        "/api/v1/scheduled_task/cancel_task", json={"uuid": response.json()["uuid"]}
    )

    assert _list_events(client)[-1]["type"] == "scheduled_task_cancelled"


def test_delete_old_events(client, testdb):
    utcnow = ktp_controller.utils.utcnow()
    for subject_id, age_days in (("old", 31), ("new", 29)):
        testdb.add(
            models.Event(
                dbrow_created_at=utcnow - datetime.timedelta(days=age_days),
                type="command_sent",
                subject_id=subject_id,
                data={},
            )
        )
    testdb.commit()

    response = client.post(
        "/api/v1/event/delete_old_events", json={"older_than_days": 30}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == 1
    assert [event["subject_id"] for event in _list_events(client)] == ["new"]


def test_responses_identify_by_uuid_and_never_expose_dbid(client, testdb):
    task = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    ).json()
    tasks = client.post("/api/v1/scheduled_task/list_tasks", json={}).json()
    events = _list_events(client)

    for item in [task, *tasks, *events]:
        assert uuid.UUID(item["uuid"])
        assert "dbid" not in item
    assert events[0]["uuid"] != task["uuid"]
    assert events[0]["subject_id"] == task["uuid"]
