import datetime

import pytest
import sqlalchemy.exc

# Internal imports
from ktp_controller.api import models

# Relative imports
from .utils import assert_response

# Each test function executes in a separate session, each session
# starts with an empty database.


def test_create_task__when_idle(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "noop", "args": {"message": "hi"}},
            "when": [{"idle": True}],
        },
    )
    assert_response(response, expected_status_code=200)

    created = response.json()
    assert created["task"] == {"type": "noop", "args": {"message": "hi"}}
    assert created["when"] == [{"idle": True}]
    assert created["state"] == "pending"

    db_task = testdb.query(models.BackgroundTask).one()
    assert db_task.task_type == "noop"
    assert db_task.requires_idle
    assert db_task.not_before is None
    assert db_task.state == "pending"


def test_create_task__when_idle_denormalizes_not_before(client, testdb, utcnow):
    # Millisecond precision: strfdt() (used for the response's JSON
    # timestamps) truncates below that, so a sub-millisecond utcnow
    # would make the round-trip comparison below spuriously fail.
    not_before = (utcnow + datetime.timedelta(hours=1)).replace(microsecond=0)

    response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "noop"},
            "when": [{"idle": True}, "AND", {"not_before": not_before.isoformat()}],
        },
    )
    assert_response(response, expected_status_code=200)

    created = response.json()
    assert datetime.datetime.fromisoformat(created["when"][2]["not_before"]) == (
        not_before
    )

    db_task = testdb.query(models.BackgroundTask).one()
    assert db_task.not_before.replace(tzinfo=datetime.UTC) == not_before


def test_create_task__invalid_payload(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "not_a_real_type"},
            "when": [{"idle": True}],
        },
    )
    assert_response(response, expected_status_code=422)
    assert testdb.query(models.BackgroundTask).all() == []


def test_create_task__rejects_empty_when(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": []},
    )
    assert_response(response, expected_status_code=422)
    assert testdb.query(models.BackgroundTask).all() == []


def test_get_due_tasks__when_idle_requires_is_idle_and_not_before_passed(
    client, testdb, utcnow
):
    past_response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "noop"},
            "when": [
                {"idle": True},
                "AND",
                {"not_before": (utcnow - datetime.timedelta(minutes=1)).isoformat()},
            ],
        },
    )
    assert_response(past_response, expected_status_code=200)
    past_uuid = past_response.json()["uuid"]

    future_response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "install-abitti2", "args": {"version": "latest"}},
            "when": [
                {"idle": True},
                "AND",
                {"not_before": (utcnow + datetime.timedelta(hours=1)).isoformat()},
            ],
        },
    )
    assert_response(future_response, expected_status_code=200)

    response = client.post(
        "/api/v1/background_task/get_due_tasks", json={"is_idle": False}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == []

    response = client.post(
        "/api/v1/background_task/get_due_tasks", json={"is_idle": True}
    )
    assert_response(response, expected_status_code=200)
    assert [t["uuid"] for t in response.json()] == [past_uuid]


def test_get_due_tasks__excludes_non_pending(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post(
        "/api/v1/background_task/get_due_tasks", json={"is_idle": True}
    )
    assert_response(response, expected_status_code=200)
    assert response.json() == []


def test_mark_task_running__transitions_from_pending(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]

    response = client.post(
        "/api/v1/background_task/mark_task_running", json={"uuid": uuid}
    )
    assert_response(response, expected_status_code=200)
    assert response.json()["state"] == "running"
    assert response.json()["started_at"] is not None


def test_mark_task_running__rejects_already_running(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post(
        "/api/v1/background_task/mark_task_running", json={"uuid": uuid}
    )
    assert_response(response, expected_status_code=409)


def test_mark_task_running__unknown_uuid_is_404(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/mark_task_running",
        json={"uuid": "5f0c6a52-8f0e-4d0a-9b43-3f4a0f7c2a11"},
    )
    assert_response(response, expected_status_code=404)


def test_mark_task_finished__succeeded_and_failed(client, testdb, utcnow):
    for next_state, last_error in (("succeeded", None), ("failed", "boom")):
        create_response = client.post(
            "/api/v1/background_task/create_task",
            json={"task": {"type": "noop"}, "when": [{"idle": True}]},
        )
        uuid = create_response.json()["uuid"]
        client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

        response = client.post(
            "/api/v1/background_task/mark_task_finished",
            json={"uuid": uuid, "state": next_state, "last_error": last_error},
        )
        assert_response(response, expected_status_code=200)
        assert response.json()["state"] == next_state
        assert response.json()["last_error"] == last_error
        assert response.json()["finished_at"] is not None


def test_mark_task_finished__rejects_invalid_target_state(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post(
        "/api/v1/background_task/mark_task_finished",
        json={"uuid": uuid, "state": "pending"},
    )
    assert_response(response, expected_status_code=422)


def test_mark_task_finished__rejects_last_error_on_success(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post(
        "/api/v1/background_task/mark_task_finished",
        json={"uuid": uuid, "state": "succeeded", "last_error": "boom"},
    )
    assert_response(response, expected_status_code=422)


def test_mark_task_finished__rejects_non_running_task(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]

    response = client.post(
        "/api/v1/background_task/mark_task_finished",
        json={"uuid": uuid, "state": "succeeded"},
    )
    assert_response(response, expected_status_code=409)


def test_cancel_task__transitions_from_pending(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]

    response = client.post("/api/v1/background_task/cancel_task", json={"uuid": uuid})
    assert_response(response, expected_status_code=200)
    assert response.json()["state"] == "cancelled"


def test_cancel_task__rejects_non_pending_task(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post("/api/v1/background_task/cancel_task", json={"uuid": uuid})
    assert_response(response, expected_status_code=409)


def test_list_tasks__filters_by_state(client, testdb, utcnow):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    pending_uuid = create_response.json()["uuid"]

    create_response2 = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "install-abitti2", "args": {"version": "latest"}},
            "when": [{"idle": True}],
        },
    )
    running_uuid = create_response2.json()["uuid"]
    client.post(
        "/api/v1/background_task/mark_task_running", json={"uuid": running_uuid}
    )

    response = client.post("/api/v1/background_task/list_tasks", json={})
    assert_response(response, expected_status_code=200)
    assert {t["uuid"] for t in response.json()} == {pending_uuid, running_uuid}

    response = client.post(
        "/api/v1/background_task/list_tasks", json={"state": "pending"}
    )
    assert_response(response, expected_status_code=200)
    assert [t["uuid"] for t in response.json()] == [pending_uuid]


def test_requeue_stale_running_tasks__moves_running_back_to_pending(
    client, testdb, utcnow
):
    create_response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )
    uuid = create_response.json()["uuid"]
    client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = client.post("/api/v1/background_task/requeue_stale_running_tasks")
    assert_response(response, expected_status_code=200)
    assert response.json() == 1

    db_task = testdb.query(models.BackgroundTask).filter_by(uuid=uuid).one()
    assert db_task.state == "pending"
    assert db_task.started_at is None

    response = client.post("/api/v1/background_task/requeue_stale_running_tasks")
    assert_response(response, expected_status_code=200)
    assert response.json() == 0


def _create_noop_task(client):
    return client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"idle": True}]},
    )


@pytest.mark.parametrize("state", ["pending", "running"])
def test_create_task__rejects_second_active_task_of_same_type(
    client, testdb, utcnow, state
):
    uuid = _create_noop_task(client).json()["uuid"]
    if state == "running":
        client.post("/api/v1/background_task/mark_task_running", json={"uuid": uuid})

    response = _create_noop_task(client)

    assert_response(response, expected_status_code=409)
    assert response.json()["detail"] == (
        f"background task {uuid} of type 'noop' is already {state}"
    )
    assert testdb.query(models.BackgroundTask).count() == 1


def test_create_task__allows_new_task_after_previous_one_ended(client, testdb, utcnow):
    uuid = _create_noop_task(client).json()["uuid"]
    client.post("/api/v1/background_task/cancel_task", json={"uuid": uuid})

    assert_response(_create_noop_task(client), expected_status_code=200)


def test_database_rejects_second_active_task_of_same_type(client, testdb, utcnow):
    _create_noop_task(client)
    db_task = testdb.query(models.BackgroundTask).one()
    testdb.add(
        models.BackgroundTask(
            task_type=db_task.task_type,
            args=db_task.args,
            conditions=db_task.conditions,
            requires_idle=db_task.requires_idle,
            state="running",
            state_changed_at=utcnow,
        )
    )

    with pytest.raises(sqlalchemy.exc.IntegrityError):
        testdb.commit()


def test_create_task__install_requires_idle(client, testdb, utcnow):
    response = client.post(
        "/api/v1/background_task/create_task",
        json={
            "task": {"type": "install-abitti2", "args": {"version": "latest"}},
            "when": [{"not_before": utcnow.isoformat()}],
        },
    )

    assert_response(response, expected_status_code=422)
    assert testdb.query(models.BackgroundTask).all() == []


def test_get_due_tasks__without_idle_condition_is_due_when_busy(client, testdb, utcnow):
    past = (utcnow - datetime.timedelta(minutes=1)).isoformat()
    response = client.post(
        "/api/v1/background_task/create_task",
        json={"task": {"type": "noop"}, "when": [{"not_before": past}]},
    )

    due = client.post("/api/v1/background_task/get_due_tasks", json={"is_idle": False})

    assert [t["uuid"] for t in due.json()] == [response.json()["uuid"]]
