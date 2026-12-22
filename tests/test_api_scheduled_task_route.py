import datetime

# Internal imports
import pytest

from ktp_controller.api import models

# Relative imports
from .utils import assert_response

# Each test function executes in a separate session, each session
# starts with an empty database.


def test_create_task__immediate_trigger(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop", "message": "hi"},
            "trigger": {"kind": "immediate"},
            "created_by": "admin1",
        },
    )
    assert_response(response, expected_status_code=200)

    created = response.json()
    assert created["task_type"] == "noop"
    assert created["payload"] == {"type": "noop", "message": "hi"}
    assert created["trigger_kind"] == "immediate"
    assert created["not_before"] is None
    assert created["state"] == "pending"
    assert created["created_by"] == "admin1"

    db_task = testdb.query(models.ScheduledTask).one()
    assert db_task.task_type == "noop"
    assert db_task.trigger_kind == "immediate"
    assert db_task.not_before is None
    assert db_task.state == "pending"


def test_create_task__when_idle_trigger_denormalizes_not_before(client, testdb, utcnow):
    # Millisecond precision: strfdt() (used for the response's JSON
    # timestamps) truncates below that, so a sub-millisecond utcnow
    # would make the round-trip comparison below spuriously fail.
    not_before = (utcnow + datetime.timedelta(hours=1)).replace(microsecond=0)

    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop"},
            "trigger": {
                "kind": "when_idle",
                "not_before": not_before.isoformat(),
            },
        },
    )
    assert_response(response, expected_status_code=200)

    created = response.json()
    assert created["trigger_kind"] == "when_idle"
    assert created["not_before"] is not None
    assert datetime.datetime.fromisoformat(created["not_before"]) == not_before

    db_task = testdb.query(models.ScheduledTask).one()
    assert db_task.not_before.replace(tzinfo=datetime.UTC) == not_before


def test_create_task__invalid_payload(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "not_a_real_type"},
            "trigger": {"kind": "immediate"},
        },
    )
    assert_response(response, expected_status_code=422)
    assert testdb.query(models.ScheduledTask).all() == []


def test_get_due_tasks__immediate_is_always_due(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    assert_response(response, expected_status_code=200)
    dbid = response.json()["dbid"]

    for is_idle in (True, False):
        response = client.post(
            "/api/v1/scheduled_task/get_due_tasks", json={"is_idle": is_idle}
        )
        assert_response(response, expected_status_code=200)
        assert [t["dbid"] for t in response.json()] == [dbid]


def test_get_due_tasks__when_idle_requires_is_idle_and_not_before_passed(
    client, testdb, utcnow
):
    past_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop"},
            "trigger": {
                "kind": "when_idle",
                "not_before": (utcnow - datetime.timedelta(minutes=1)).isoformat(),
            },
        },
    )
    assert_response(past_response, expected_status_code=200)
    past_dbid = past_response.json()["dbid"]

    future_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop"},
            "trigger": {
                "kind": "when_idle",
                "not_before": (utcnow + datetime.timedelta(hours=1)).isoformat(),
            },
        },
    )
    assert_response(future_response, expected_status_code=200)

    response = client.post(
        "/api/v1/scheduled_task/get_due_tasks", json={"is_idle": False}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == []

    response = client.post(
        "/api/v1/scheduled_task/get_due_tasks", json={"is_idle": True}
    )
    assert_response(response, expected_status_code=200)
    assert [t["dbid"] for t in response.json()] == [past_dbid]


def test_get_due_tasks__excludes_non_pending(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post(
        "/api/v1/scheduled_task/get_due_tasks", json={"is_idle": True}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == []


def test_mark_task_running__transitions_from_pending(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]

    response = client.post(
        "/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid}
    )
    assert_response(response, expected_status_code=200)
    assert response.json()["state"] == "running"
    assert response.json()["started_at"] is not None


def test_mark_task_running__rejects_already_running(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post(
        "/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid}
    )
    assert_response(response, expected_status_code=409)


def test_mark_task_running__unknown_dbid_is_404(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/mark_task_running", json={"dbid": 999}
    )
    assert_response(response, expected_status_code=404)


def test_mark_task_finished__succeeded_and_failed(client, testdb, utcnow):
    for next_state, last_error in (("succeeded", None), ("failed", "boom")):
        create_response = client.post(
            "/api/v1/scheduled_task/create_task",
            json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
        )
        dbid = create_response.json()["dbid"]
        client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

        response = client.post(
            "/api/v1/scheduled_task/mark_task_finished",
            json={"dbid": dbid, "state": next_state, "last_error": last_error},
        )
        assert_response(response, expected_status_code=200)
        assert response.json()["state"] == next_state
        assert response.json()["last_error"] == last_error
        assert response.json()["finished_at"] is not None


def test_mark_task_finished__rejects_invalid_target_state(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post(
        "/api/v1/scheduled_task/mark_task_finished",
        json={"dbid": dbid, "state": "pending"},
    )
    assert_response(response, expected_status_code=422)


def test_mark_task_finished__rejects_last_error_on_success(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post(
        "/api/v1/scheduled_task/mark_task_finished",
        json={"dbid": dbid, "state": "succeeded", "last_error": "boom"},
    )
    assert_response(response, expected_status_code=422)


def test_mark_task_finished__rejects_non_running_task(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]

    response = client.post(
        "/api/v1/scheduled_task/mark_task_finished",
        json={"dbid": dbid, "state": "succeeded"},
    )
    assert_response(response, expected_status_code=409)


def test_cancel_task__transitions_from_pending(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]

    response = client.post("/api/v1/scheduled_task/cancel_task", json={"dbid": dbid})
    assert_response(response, expected_status_code=200)
    assert response.json()["state"] == "cancelled"


def test_cancel_task__rejects_non_pending_task(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post("/api/v1/scheduled_task/cancel_task", json={"dbid": dbid})
    assert_response(response, expected_status_code=409)


def test_list_tasks__filters_by_state(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    pending_dbid = create_response.json()["dbid"]

    create_response2 = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    running_dbid = create_response2.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": running_dbid})

    response = client.post("/api/v1/scheduled_task/list_tasks", json={})
    assert_response(response, expected_status_code=200)
    assert {t["dbid"] for t in response.json()} == {pending_dbid, running_dbid}

    response = client.post(
        "/api/v1/scheduled_task/list_tasks", json={"state": "pending"}
    )
    assert_response(response, expected_status_code=200)
    assert [t["dbid"] for t in response.json()] == [pending_dbid]


def test_requeue_stale_running_tasks__moves_running_back_to_pending(
    client, testdb, utcnow
):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post("/api/v1/scheduled_task/requeue_stale_running_tasks")
    assert_response(response, expected_status_code=200)
    assert response.json() == 1

    db_task = testdb.query(models.ScheduledTask).filter_by(dbid=dbid).one()
    assert db_task.state == "pending"
    assert db_task.started_at is None

    response = client.post("/api/v1/scheduled_task/requeue_stale_running_tasks")
    assert_response(response, expected_status_code=200)
    assert response.json() == 0


@pytest.mark.parametrize(
    ("trigger_kind", "expected_send_count"), [("immediate", 1), ("when_idle", 0)]
)
def test_create_task__asks_agent_to_check_only_immediate_tasks(
    client, testdb, utcnow, mocker, trigger_kind, expected_send_count
):
    send_mock = mocker.patch("ktp_controller.agent.utils.send_command")

    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": trigger_kind}},
    )

    assert_response(response, expected_status_code=200)
    assert send_mock.await_count == expected_send_count


def test_create_task__succeeds_when_agent_cannot_be_asked(
    client, testdb, utcnow, mocker
):
    mocker.patch(
        "ktp_controller.agent.utils.send_command",
        side_effect=RuntimeError("redis down"),
    )

    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )

    assert_response(response, expected_status_code=200)
