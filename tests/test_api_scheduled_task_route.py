import datetime

import pytest
import sqlalchemy.exc

# Internal imports
from ktp_controller.api import models

# Relative imports
from .utils import assert_response

# Each test function executes in a separate session, each session
# starts with an empty database.


def test_create_task__when_idle_trigger(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "noop", "message": "hi"},
            "trigger": {"kind": "when_idle"},
            "created_by": "admin1",
        },
    )
    assert_response(response, expected_status_code=200)

    created = response.json()
    assert created["task_type"] == "noop"
    assert created["payload"] == {"type": "noop", "message": "hi"}
    assert created["trigger_kind"] == "when_idle"
    assert created["not_before"] is None
    assert created["state"] == "pending"
    assert created["created_by"] == "admin1"

    db_task = testdb.query(models.ScheduledTask).one()
    assert db_task.task_type == "noop"
    assert db_task.trigger_kind == "when_idle"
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
            "trigger": {"kind": "when_idle"},
        },
    )
    assert_response(response, expected_status_code=422)
    assert testdb.query(models.ScheduledTask).all() == []


def test_create_task__rejects_immediate_trigger(client, testdb, utcnow):
    response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "immediate"}},
    )
    assert_response(response, expected_status_code=422)
    assert testdb.query(models.ScheduledTask).all() == []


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
            "payload": {"type": "install-abitti2", "version": "latest"},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
            json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    )
    dbid = create_response.json()["dbid"]

    response = client.post("/api/v1/scheduled_task/cancel_task", json={"dbid": dbid})
    assert_response(response, expected_status_code=200)
    assert response.json()["state"] == "cancelled"


def test_cancel_task__rejects_non_pending_task(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    )
    dbid = create_response.json()["dbid"]
    client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = client.post("/api/v1/scheduled_task/cancel_task", json={"dbid": dbid})
    assert_response(response, expected_status_code=409)


def test_list_tasks__filters_by_state(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    )
    pending_dbid = create_response.json()["dbid"]

    create_response2 = client.post(
        "/api/v1/scheduled_task/create_task",
        json={
            "payload": {"type": "install-abitti2", "version": "latest"},
            "trigger": {"kind": "when_idle"},
        },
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
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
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


def test_create_task__never_reuses_dbid(client, testdb, utcnow):
    def create_task():
        response = client.post(
            "/api/v1/scheduled_task/create_task",
            json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
        )
        assert_response(response, expected_status_code=200)
        return response.json()["dbid"]

    deleted_dbid = create_task()
    testdb.query(models.ScheduledTask).delete()
    testdb.commit()

    assert create_task() > deleted_dbid


def _create_noop_task(client):
    return client.post(
        "/api/v1/scheduled_task/create_task",
        json={"payload": {"type": "noop"}, "trigger": {"kind": "when_idle"}},
    )


@pytest.mark.parametrize("state", ["pending", "running"])
def test_create_task__rejects_second_active_task_of_same_type(
    client, testdb, utcnow, state
):
    dbid = _create_noop_task(client).json()["dbid"]
    if state == "running":
        client.post("/api/v1/scheduled_task/mark_task_running", json={"dbid": dbid})

    response = _create_noop_task(client)

    assert_response(response, expected_status_code=409)
    assert response.json()["detail"] == (
        f"scheduled task {dbid} of type 'noop' is already {state}"
    )
    assert testdb.query(models.ScheduledTask).count() == 1


def test_create_task__allows_new_task_after_previous_one_ended(client, testdb, utcnow):
    dbid = _create_noop_task(client).json()["dbid"]
    client.post("/api/v1/scheduled_task/cancel_task", json={"dbid": dbid})

    assert_response(_create_noop_task(client), expected_status_code=200)


def test_database_rejects_second_active_task_of_same_type(client, testdb, utcnow):
    _create_noop_task(client)
    db_task = testdb.query(models.ScheduledTask).one()
    testdb.add(
        models.ScheduledTask(
            task_type=db_task.task_type,
            payload=db_task.payload,
            trigger_kind=db_task.trigger_kind,
            trigger=db_task.trigger,
            state="running",
            state_changed_at=utcnow,
        )
    )

    with pytest.raises(sqlalchemy.exc.IntegrityError):
        testdb.commit()
