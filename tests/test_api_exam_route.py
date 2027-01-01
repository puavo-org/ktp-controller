# Standard library imports
import datetime
import uuid

import pytest

import ktp_controller.api.client
import ktp_controller.api.exam.routes
import ktp_controller.api.exam.schemas
import ktp_controller.utils

# Internal imports
from ktp_controller.api import models
from ktp_controller.examomatic.mock.utils import (
    get_synthetic_exam_info,
    read_exam_info,
)

# Relative imports
from .utils import assert_response

# Each test function executes in a separate session, each session
# starts with an empty database.


def test_save_exam_info__invalid_input(client, testdb, utcnow):
    assert testdb.query(models.ExamInfo).all() == []

    response = client.post("/api/v1/exam/save_exam_info", data={})
    assert_response(response, expected_status_code=422)

    response = client.post("/api/v1/exam/save_exam_info", json={})
    assert_response(response, expected_status_code=422)

    response = client.post(
        "/api/v1/exam/save_exam_info",
        json={
            "scheduled_exams": [],
            "scheduled_exam_packages": [],
            "request_id": 123,  # invalid request_id
            "raw_data": {},
        },
    )
    assert_response(response, expected_status_code=422)

    response = client.post(
        "/api/v1/exam/save_exam_info",
        json={
            "scheduled_exams": [],
            "scheduled_exam_packages": [],
            "request_id": "req123",
            "raw_data": [],  # invalid raw_data, must be dict
            "extrafield": 3,
        },
    )
    assert_response(response, expected_status_code=422)

    response = client.post(
        "/api/v1/exam/save_exam_info",
        json={
            "scheduled_exams": [],
            "scheduled_exam_packages": [],
            "request_id": "req123",
            "raw_data": {},
            "nonexistingbadfield": 3,  # fields not in the schema must not be accepted
        },
    )
    assert_response(response, expected_status_code=422)

    # There are unlimited number of ways the input could be invalid;
    # the point of these assertions is to ensure the input is
    # validated somehow. And because we use Pydantic, the input is
    # validated against schema models.

    # And after all failed attempts to save invalid input, the database should be still empty.
    assert testdb.query(models.ExamInfo).all() == []


def test_save_exam_info__valid_minimal_input(client, testdb, utcnow):
    assert testdb.query(models.ExamInfo).all() == []

    api_exam_info = {
        "scheduled_exams": [],
        "scheduled_exam_packages": [],
        "request_id": "some_kind_of_request_id1",
        # raw_data does not have any functional value, it is just
        # stored to DB as is for debugging and error tracking
        # purposes. So, we just leave this empty in these tests. In
        # real world, the original raw data received from Exam-O-Matic is
        # stored here.
        "raw_data": {},
    }

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    assert response.json() is None  # save_exam_info does not return anything currently

    db_exam_info = testdb.query(models.ExamInfo).one()

    assert db_exam_info.raw_data == api_exam_info["raw_data"]
    assert db_exam_info.request_id == api_exam_info["request_id"]


def test_save_exam_info__valid_minimal_input_but_save_twice(client, testdb, utcnow):
    assert testdb.query(models.ExamInfo).count() == 0

    api_exam_info = {
        "scheduled_exams": [],
        "scheduled_exam_packages": [],
        "request_id": "some_kind_of_request_id1",
        "raw_data": {},
    }

    response1 = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response1, expected_status_code=200)

    assert testdb.query(models.ExamInfo).count() == 1

    response2 = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response2, expected_status_code=409)

    assert testdb.query(models.ExamInfo).count() == 1


def test_save_exam_info__valid_minimal_input_but_save_twice_but_with_different_request_ids(
    client, testdb, utcnow
):
    assert testdb.query(models.ExamInfo).all() == []

    api_exam_info = {
        "scheduled_exams": [],
        "scheduled_exam_packages": [],
        "request_id": "some_kind_of_request_id1",
        "raw_data": {},
    }

    response1 = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response1, expected_status_code=200)

    assert testdb.query(models.ExamInfo).count() == 1

    api_exam_info["request_id"] = "different_id"
    response2 = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response2, expected_status_code=200)

    assert testdb.query(models.ExamInfo).count() == 2


def test_save_exam_info__real_anonymized_input(client, testdb, utcnow):
    assert testdb.query(models.ExamInfo).all() == []

    eom_exam_info = read_exam_info("REQ1.json")

    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    assert response.json() is None

    db_exam_info = testdb.query(models.ExamInfo).one()

    assert db_exam_info.raw_data == api_exam_info["raw_data"] == eom_exam_info
    assert (
        db_exam_info.request_id
        == api_exam_info["request_id"]
        == eom_exam_info["request_id"]
    )

    for i in range(len(eom_exam_info["schedules"])):
        assert (
            ktp_controller.api.exam.schemas.ScheduledExam(
                **api_exam_info["scheduled_exams"][i]
            ).model_dump()
            == client.post(
                "/api/v1/exam/get_scheduled_exam",
                json={"external_id": eom_exam_info["schedules"][i]["id"]},
            ).json()
        )


def test_save_exam_info__real_anonymized_input_start_time_and_end_time_switched_around(
    client, testdb, utcnow
):
    assert testdb.query(models.ExamInfo).all() == []

    eom_exam_info = read_exam_info("REQ1.json")

    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    start_time = api_exam_info["scheduled_exam_packages"][0]["start_time"]
    api_exam_info["scheduled_exam_packages"][0]["start_time"] = api_exam_info[
        "scheduled_exam_packages"
    ][0]["end_time"]
    api_exam_info["scheduled_exam_packages"][0]["end_time"] = start_time

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=422)

    assert response.json() == {
        "detail": [
            {
                "type": "value_error",
                "loc": ["body", "scheduled_exam_packages", 0],
                "msg": "Value error, ('start_time >= end_time', datetime.datetime(2025, 5, 28, 11, 15, tzinfo=datetime.timezone.utc), datetime.datetime(2025, 5, 28, 5, 0, tzinfo=datetime.timezone.utc))",
                "input": {
                    "external_id": "49cdca0d-3d77-4fe1-a69b-b89a7ddf46f0",
                    "start_time": "2025-05-28T11:15:00.000+0000",
                    "end_time": "2025-05-28T05:00:00.000+0000",
                    "lock_time": "2025-05-28T04:45:00.000+0000",
                    "locked": True,
                    "scheduled_exam_external_ids": [
                        "5db14454-8d68-47af-9e23-e1bb45170d89",
                        "fe20d1cb-c30d-47f4-88b1-3e7dd492d061",
                    ],
                    "state": None,
                    "state_changed_at": None,
                    "started_at": None,
                    "archived_at": None,
                },
                "ctx": {"error": {}},
            }
        ]
    }


def test_save_exam_info__real_anonymized_input_with_non_utc_offset_timestamps(
    client, testdb, utcnow
):
    # Regression test: timestamps sent with a non-UTC offset must be
    # converted to the equivalent UTC instant, not have their offset
    # silently dropped, since they end up in DB columns which do not
    # store timezone information.
    assert testdb.query(models.ExamInfo).all() == []

    eom_exam_info = read_exam_info("REQ1.json")

    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    def to_plus_two_offset(utc_iso_string: str) -> str:
        return (
            datetime.datetime.fromisoformat(utc_iso_string)
            .astimezone(datetime.timezone(datetime.timedelta(hours=2)))
            .isoformat()
        )

    scheduled_exam = api_exam_info["scheduled_exams"][0]
    scheduled_exam["start_time"] = to_plus_two_offset(scheduled_exam["start_time"])
    scheduled_exam["end_time"] = to_plus_two_offset(scheduled_exam["end_time"])
    scheduled_exam["modified_at"] = to_plus_two_offset(scheduled_exam["modified_at"])
    scheduled_exam["exam_file_info"]["modified_at"] = to_plus_two_offset(
        scheduled_exam["exam_file_info"]["modified_at"]
    )

    scheduled_exam_package = api_exam_info["scheduled_exam_packages"][0]
    scheduled_exam_package["start_time"] = to_plus_two_offset(
        scheduled_exam_package["start_time"]
    )
    scheduled_exam_package["end_time"] = to_plus_two_offset(
        scheduled_exam_package["end_time"]
    )
    scheduled_exam_package["lock_time"] = to_plus_two_offset(
        scheduled_exam_package["lock_time"]
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    # The values, as the API will have normalized and echoed them back
    # to UTC, are what must have actually been stored.
    expected_scheduled_exam = ktp_controller.api.exam.schemas.ScheduledExam(
        **api_exam_info["scheduled_exams"][0]
    ).model_dump()
    expected_scheduled_exam_package = (
        ktp_controller.api.exam.schemas.ScheduledExamPackage(
            **api_exam_info["scheduled_exam_packages"][0]
        ).model_dump()
    )

    db_scheduled_exam = (
        testdb.query(models.ScheduledExam)
        .filter_by(external_id=eom_exam_info["schedules"][0]["id"])
        .one()
    )
    assert db_scheduled_exam.start_time.replace(
        tzinfo=datetime.UTC
    ) == datetime.datetime.fromisoformat(expected_scheduled_exam["start_time"])
    assert db_scheduled_exam.end_time.replace(
        tzinfo=datetime.UTC
    ) == datetime.datetime.fromisoformat(expected_scheduled_exam["end_time"])
    assert db_scheduled_exam.modified_at.replace(
        tzinfo=datetime.UTC
    ) == datetime.datetime.fromisoformat(expected_scheduled_exam["modified_at"])
    assert db_scheduled_exam.exam_file_info.modified_at.replace(
        tzinfo=datetime.UTC
    ) == datetime.datetime.fromisoformat(
        expected_scheduled_exam["exam_file_info"]["modified_at"]
    )

    db_scheduled_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(
            external_id=api_exam_info["scheduled_exam_packages"][0]["external_id"]
        )
        .one()
    )
    assert db_scheduled_exam_package.lock_time.replace(
        tzinfo=datetime.UTC
    ) == datetime.datetime.fromisoformat(expected_scheduled_exam_package["lock_time"])

    assert (
        client.post(
            "/api/v1/exam/get_scheduled_exam",
            json={"external_id": eom_exam_info["schedules"][0]["id"]},
        ).json()
        == expected_scheduled_exam
    )
    assert (
        client.post(
            "/api/v1/exam/get_scheduled_exam_package",
            json={
                "external_id": api_exam_info["scheduled_exam_packages"][0][
                    "external_id"
                ]
            },
        ).json()
        == expected_scheduled_exam_package
    )


def test_get_current_exam_package__empty_database(client, testdb, utcnow):
    assert testdb.query(models.ScheduledExamPackage).all() == []

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    assert response.json() is None


@pytest.mark.parametrize(
    ("delta", "overrides", "expect_none"),
    [
        pytest.param(
            datetime.timedelta(minutes=15, seconds=1),
            {},
            True,
            id="over_15mins_to_start_time",
        ),
        pytest.param(
            datetime.timedelta(minutes=15),
            {},
            False,
            id="exactly_15mins_to_start_time",
        ),
        pytest.param(
            datetime.timedelta(minutes=14, seconds=59),
            {},
            False,
            id="under_15mins_to_start_time",
        ),
        pytest.param(
            datetime.timedelta(days=3),
            # locked is the king, lock_time does not mean anything to us.
            {"locked": True},
            False,
            id="lock_time_is_far_in_future_but_already_locked",
        ),
        pytest.param(
            -datetime.timedelta(seconds=1),
            {},
            False,
            id="it_is_past_start_time",
        ),
        pytest.param(
            -datetime.timedelta(days=1),
            {},
            True,
            id="it_is_past_end_time",
        ),
    ],
)
def test_get_current_exam_package__one_package_no_current_yet(
    client, testdb, utcnow, delta, overrides, expect_none
):
    eom_exam_info = get_synthetic_exam_info(start_time=utcnow + delta, utcnow=utcnow)
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )
    api_exam_info["scheduled_exam_packages"][0].update(overrides)

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    if expect_none:
        assert response.json() is None
    else:
        assert response.json() == api_exam_info["scheduled_exam_packages"][0]


def test_get_scheduled_exam_package__non_existing_and_existing_external_ids(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=15),
        utcnow=utcnow,
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post(
        "/api/v1/exam/get_scheduled_exam_package", json={"external_id": "foobar"}
    )
    assert_response(response, expected_status_code=200)

    assert response.json() is None

    response = client.post(
        "/api/v1/exam/get_scheduled_exam_package",
        json={
            "external_id": api_exam_info["scheduled_exam_packages"][0]["external_id"]
        },
    )
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_info["scheduled_exam_packages"][0]


def test_get_current_exam_package__multiple_locked_packages_starting_at_same_time_no_current_yet(
    client, testdb, utcnow
):
    first_api_exam_info = None
    for _i in range(10):
        eom_exam_info = get_synthetic_exam_info(
            start_time=utcnow + datetime.timedelta(minutes=14),
            utcnow=utcnow,
        )
        api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
            eom_exam_info
        )
        if first_api_exam_info is None:
            first_api_exam_info = api_exam_info

        response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
        assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    assert response.json() == first_api_exam_info["scheduled_exam_packages"][0]


def test_get_current_exam_package__multiple_locked_packages_last_saved_starting_first_no_current_yet(
    client, testdb, utcnow
):
    for i in range(10):
        eom_exam_info = get_synthetic_exam_info(
            start_time=utcnow + datetime.timedelta(minutes=14 - i),
            utcnow=utcnow,
        )
        api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
            eom_exam_info
        )

        response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
        assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_info["scheduled_exam_packages"][0]


def test_get_current_exam_package__save_package_which_starts_sooner_than_the_current(
    client, testdb, utcnow
):
    eom_exam_info1 = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=15),
        utcnow=utcnow,
    )
    api_exam_info1 = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info1
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info1)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_info1["scheduled_exam_packages"][0]

    eom_exam_info2 = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=1),
        utcnow=utcnow,
    )
    api_exam_info2 = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info2
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info2)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    # Still the same first package eventhough the package2 would start
    # sooner. The package which gets selected as current, stays
    # current until it has been archived.
    assert response.json() == api_exam_info1["scheduled_exam_packages"][0]


def test_get_current_exam_package__current_unprepared_package_past_end_time_is_aborted(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(utcnow=utcnow)
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    external_id = api_exam_info["scheduled_exam_packages"][0]["external_id"]
    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    assert db_exam_package.current
    assert db_exam_package.state is None
    assert db_exam_package.aborted_at is None

    # Simulate time passing without the package ever getting
    # prepared: its end_time is now in the past.
    db_exam_package.end_time = utcnow - datetime.timedelta(minutes=1)
    testdb.commit()

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() is None

    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    assert db_exam_package.current is False
    assert db_exam_package.state is None
    assert db_exam_package.aborted_at is not None
    assert db_exam_package.aborted_at.replace(tzinfo=datetime.UTC) >= utcnow


def test_get_current_exam_package__aborted_package_promotes_next_locked_package(
    client, testdb, utcnow
):
    eom_exam_info1 = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=5),
        utcnow=utcnow,
    )
    api_exam_info1 = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info1
    )
    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info1)
    assert_response(response, expected_status_code=200)

    eom_exam_info2 = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=10),
        utcnow=utcnow,
    )
    api_exam_info2 = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info2
    )
    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info2)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info1["scheduled_exam_packages"][0]

    external_id1 = api_exam_info1["scheduled_exam_packages"][0]["external_id"]
    db_exam_package1 = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id1)
        .one()
    )
    db_exam_package1.end_time = utcnow - datetime.timedelta(minutes=1)
    testdb.commit()

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info2["scheduled_exam_packages"][0]

    db_exam_package1 = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id1)
        .one()
    )
    assert db_exam_package1.current is False
    assert db_exam_package1.aborted_at is not None

    db_exam_package2 = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(
            external_id=api_exam_info2["scheduled_exam_packages"][0]["external_id"]
        )
        .one()
    )
    assert db_exam_package2.current is True
    assert db_exam_package2.aborted_at is None


def test_get_current_exam_package__current_prepared_package_past_end_time_is_not_aborted(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(utcnow=utcnow)
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    external_id = api_exam_info["scheduled_exam_packages"][0]["external_id"]
    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    # Simulate the package having already been prepared (state is no
    # longer None) before its end_time passed.
    db_exam_package.state = "ready"
    db_exam_package.start_time = utcnow - datetime.timedelta(minutes=2)
    db_exam_package.end_time = utcnow - datetime.timedelta(minutes=1)
    testdb.commit()

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() is not None
    assert response.json()["external_id"] == external_id

    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    assert db_exam_package.current is True
    assert db_exam_package.aborted_at is None


def test_get_current_exam_package__current_unprepared_package_not_past_end_time_is_not_aborted(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(utcnow=utcnow)
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    # Calling again before end_time has passed must not abort the
    # package, even though it is still unprepared (state is None).
    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    external_id = api_exam_info["scheduled_exam_packages"][0]["external_id"]
    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    assert db_exam_package.current is True
    assert db_exam_package.state is None
    assert db_exam_package.aborted_at is None


def test_set_current_exam_package_state__empty_database(client, testdb, utcnow):
    response = client.post(
        "/api/v1/exam/set_current_exam_package_state",
        json={"external_id": str(uuid.uuid4()), "state": "ready"},
    )

    assert_response(response, expected_status_code=409)
    assert response.json() == {"detail": "scheduled exam package is not current"}


def test_set_current_exam_package_state__empty_database_invalid_input(
    client, testdb, utcnow
):
    response = client.post(
        "/api/v1/exam/set_current_exam_package_state",
        json={"external_id": str(uuid.uuid4()), "state": "burp"},
    )

    assert_response(response, expected_status_code=422)
    assert response.json() == {
        "detail": [
            {
                "ctx": {
                    "expected": "'ready', 'running', 'stopping', 'stopped' or "
                    "'archived'"
                },
                "input": "burp",
                "loc": ["body", "state"],
                "msg": "Input should be 'ready', 'running', 'stopping', "
                "'stopped' or 'archived'",
                "type": "enum",
            },
        ]
    }


def test_set_current_exam_package_state__set_state_of_exam_package_which_is_not_current(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=14),
        utcnow=utcnow,
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post(
        "/api/v1/exam/set_current_exam_package_state",
        json={
            "external_id": api_exam_info["scheduled_exam_packages"][0]["external_id"],
            "state": "ready",
        },
    )

    assert_response(response, expected_status_code=409)
    assert response.json() == {"detail": "scheduled exam package is not current"}


def test_set_current_exam_package_state__set_state_of_current_exam_package_invalid_transition(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=14),
        utcnow=utcnow,
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    response = client.post(
        "/api/v1/exam/set_current_exam_package_state",
        json={
            "external_id": api_exam_info["scheduled_exam_packages"][0]["external_id"],
            "state": "running",
        },
    )

    assert_response(response, expected_status_code=409)
    assert response.json() == {
        "detail": "state of the current exam package cannot be changed to running"
    }


def test_set_current_exam_package_state__set_state_of_current_exam_package_valid_transitions(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=14),
        utcnow=utcnow,
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    state = api_exam_info["scheduled_exam_packages"][0].pop("state")

    assert state is None
    assert api_exam_info["scheduled_exam_packages"][0].pop("state_changed_at") is None
    assert api_exam_info["scheduled_exam_packages"][0].pop("started_at") is None
    assert api_exam_info["scheduled_exam_packages"][0].pop("archived_at") is None

    for next_state in ("ready", "running", "stopping", "stopped", "archived"):
        utcnow_before_state_change = ktp_controller.utils.utcnow()
        response = client.post(
            "/api/v1/exam/set_current_exam_package_state",
            json={
                "external_id": api_exam_info["scheduled_exam_packages"][0][
                    "external_id"
                ],
                "state": next_state,
            },
        )
        assert_response(response, expected_status_code=200)
        assert response.json() == state
        state = next_state

        get_current_exam_package_response = client.post(
            "/api/v1/exam/get_current_exam_package"
        )
        assert_response(get_current_exam_package_response, expected_status_code=200)

        if next_state == "archived":
            # Exam package is now in the final state, so it is not current anymore
            assert get_current_exam_package_response.json() is None

            response = client.post("/api/v1/exam/get_current_exams")
            assert_response(response, expected_status_code=200)
            assert response.json() == []

            db_scheduled_exam_package = (
                testdb.query(models.ScheduledExamPackage)
                .filter_by(
                    external_id=api_exam_info["scheduled_exam_packages"][0][
                        "external_id"
                    ]
                )
                .one()
            )

            assert db_scheduled_exam_package.state == "archived"

            assert (
                db_scheduled_exam_package.archived_at.replace(tzinfo=datetime.UTC)
                > utcnow_before_state_change
            )
            assert (
                db_scheduled_exam_package.archived_at
                == db_scheduled_exam_package.state_changed_at
            )
        else:
            current_exam_package = get_current_exam_package_response.json()
            state_changed_at = datetime.datetime.fromisoformat(
                current_exam_package.pop("state_changed_at")
            )
            assert current_exam_package.pop("state") == next_state
            assert state_changed_at > utcnow_before_state_change

            started_at = current_exam_package.pop("started_at")
            if next_state == "running":
                assert datetime.datetime.fromisoformat(started_at) == state_changed_at

            current_exam_package.pop("archived_at")

            assert current_exam_package == api_exam_info["scheduled_exam_packages"][0]

            # "Changing" the state again to the same state does not have any affect.
            response = client.post(
                "/api/v1/exam/set_current_exam_package_state",
                json={
                    "external_id": api_exam_info["scheduled_exam_packages"][0][
                        "external_id"
                    ],
                    "state": next_state,
                },
            )
            assert_response(response, expected_status_code=200)
            assert response.json() == next_state

            get_current_exam_package_response2 = client.post(
                "/api/v1/exam/get_current_exam_package"
            )
            assert_response(
                get_current_exam_package_response2, expected_status_code=200
            )
            assert (
                get_current_exam_package_response.json()
                == get_current_exam_package_response2.json()
            )


def test_set_current_exam_package_state__multiple_locked_packages(
    client, testdb, utcnow
):
    api_exam_infos = []
    for i in range(4):
        eom_exam_info = get_synthetic_exam_info(
            start_time=utcnow + datetime.timedelta(minutes=5 * i),
            duration=datetime.timedelta(10),
            utcnow=utcnow,
        )
        api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
            eom_exam_info
        )

        assert api_exam_info["scheduled_exam_packages"][0]["locked"]

        api_exam_infos.append(api_exam_info)

        response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
        assert_response(response, expected_status_code=200)

    for i in range(4):
        response = client.post("/api/v1/exam/get_current_exams")
        assert_response(response, expected_status_code=200)

        assert [e["external_id"] for e in response.json()] == api_exam_infos[i][
            "scheduled_exam_packages"
        ][0]["scheduled_exam_external_ids"]

        response = client.post("/api/v1/exam/get_current_exam_package")
        assert_response(response, expected_status_code=200)

        assert response.json() == api_exam_infos[i]["scheduled_exam_packages"][0]

        state = api_exam_infos[i]["scheduled_exam_packages"][0].pop("state")

        assert state is None

        for next_state in ("ready", "running", "stopping", "stopped", "archived"):
            response = client.post(
                "/api/v1/exam/set_current_exam_package_state",
                json={
                    "external_id": api_exam_infos[i]["scheduled_exam_packages"][0][
                        "external_id"
                    ],
                    "state": next_state,
                },
            )
            assert_response(response, expected_status_code=200)
            assert response.json() == state
            state = next_state


def test_get_next_exam_packages__empty_database(client, testdb, utcnow):
    assert testdb.query(models.ScheduledExamPackage).all() == []

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == []


def test_get_next_exam_packages__unlocked_package_is_included(client, testdb, utcnow):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(hours=1), utcnow=utcnow
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )
    assert not api_exam_info["scheduled_exam_packages"][0]["locked"]

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_info["scheduled_exam_packages"]


def test_get_next_exam_packages__locked_package_is_included_after_the_current(
    client, testdb, utcnow
):
    api_exam_infos = []
    for minutes in (10, 15):
        eom_exam_info = get_synthetic_exam_info(
            start_time=utcnow + datetime.timedelta(minutes=minutes), utcnow=utcnow
        )
        api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
            eom_exam_info
        )
        assert api_exam_info["scheduled_exam_packages"][0]["locked"]
        response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
        assert_response(response, expected_status_code=200)
        api_exam_infos.append(api_exam_info)

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == api_exam_infos[1]["scheduled_exam_packages"]


def test_get_next_exam_packages__first_locked_package_becomes_current(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=15), utcnow=utcnow
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )
    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == []
    assert testdb.query(models.ScheduledExamPackage).one().current


def test_get_next_exam_packages__current_package_is_excluded(client, testdb, utcnow):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=15), utcnow=utcnow
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    # Promotes the package to current.
    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)
    assert response.json() == api_exam_info["scheduled_exam_packages"][0]

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == []


def test_get_next_exam_packages__package_past_its_end_time_is_excluded(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow - datetime.timedelta(days=1), utcnow=utcnow
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == []


def test_get_next_exam_packages__ordered_by_start_time(client, testdb, utcnow):
    later_eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(hours=2), utcnow=utcnow
    )
    later_api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        later_eom_exam_info
    )
    response = client.post("/api/v1/exam/save_exam_info", json=later_api_exam_info)
    assert_response(response, expected_status_code=200)

    sooner_eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(hours=1), utcnow=utcnow
    )
    sooner_api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        sooner_eom_exam_info
    )
    response = client.post("/api/v1/exam/save_exam_info", json=sooner_api_exam_info)
    assert_response(response, expected_status_code=200)

    response = client.post("/api/v1/exam/get_next_exam_packages")
    assert_response(response, expected_status_code=200)

    assert response.json() == [
        sooner_api_exam_info["scheduled_exam_packages"][0],
        later_api_exam_info["scheduled_exam_packages"][0],
    ]


def test_abort_current_exam_package__sets_state_aborted_at_and_clears_current(
    client, testdb, utcnow
):
    eom_exam_info = get_synthetic_exam_info(
        start_time=utcnow + datetime.timedelta(minutes=14),
        utcnow=utcnow,
    )
    api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
        eom_exam_info
    )
    external_id = api_exam_info["scheduled_exam_packages"][0]["external_id"]

    response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
    assert_response(response, expected_status_code=200)

    # Marks the exam package "current" (a side-effect of looking it
    # up), a precondition for set_current_exam_package_state below.
    response = client.post("/api/v1/exam/get_current_exam_package")
    assert_response(response, expected_status_code=200)

    for next_state in ("ready", "running"):
        response = client.post(
            "/api/v1/exam/set_current_exam_package_state",
            json={"external_id": external_id, "state": next_state},
        )
        assert_response(response, expected_status_code=200)

    db_exam_package = (
        testdb.query(models.ScheduledExamPackage)
        .filter_by(external_id=external_id)
        .one()
    )
    assert db_exam_package.state == "running"
    assert db_exam_package.current is True
    assert db_exam_package.aborted_at is None

    utcnow_before_abort = ktp_controller.utils.utcnow()

    ktp_controller.api.exam.routes.abort_current_exam_package(testdb, db_exam_package)

    testdb.refresh(db_exam_package)
    assert db_exam_package.current is False
    assert db_exam_package.aborted_at.replace(tzinfo=datetime.UTC) > utcnow_before_abort

    get_current_exam_package_response = client.post(
        "/api/v1/exam/get_current_exam_package"
    )
    assert_response(get_current_exam_package_response, expected_status_code=200)
    assert get_current_exam_package_response.json() is None


def test_delete_current_and_next_exam_packages__keeps_past_ones_and_exams(
    client, testdb, utcnow
):
    def _save(start_time):
        api_exam_info = ktp_controller.api.client.eom_exam_info_to_api_exam_info(
            get_synthetic_exam_info(start_time=start_time, utcnow=utcnow)
        )
        response = client.post("/api/v1/exam/save_exam_info", json=api_exam_info)
        assert_response(response, expected_status_code=200)
        return api_exam_info["scheduled_exam_packages"][0]["external_id"]

    past_id = _save(utcnow - datetime.timedelta(days=2))
    archived_id = _save(utcnow - datetime.timedelta(minutes=1))
    current_id = _save(utcnow + datetime.timedelta(minutes=5))
    locked_next_id = _save(utcnow + datetime.timedelta(minutes=10))
    unlocked_next_id = _save(utcnow + datetime.timedelta(days=1))

    db_packages = {
        p.external_id: p for p in testdb.query(models.ScheduledExamPackage).all()
    }
    db_packages[archived_id].state = "archived"
    db_packages[current_id].state = "running"
    db_packages[current_id].current = True
    testdb.commit()
    assert db_packages[locked_next_id].locked is True
    assert db_packages[unlocked_next_id].locked is False
    exam_count = testdb.query(models.ScheduledExam).count()

    deleted_exam_ids = {
        exam.external_id
        for external_id in (current_id, locked_next_id, unlocked_next_id)
        for exam in db_packages[external_id].scheduled_exams
    }
    assert deleted_exam_ids

    deleted = ktp_controller.api.exam.routes.delete_current_and_next_exam_packages(
        testdb
    )

    assert deleted == [current_id, locked_next_id, unlocked_next_id]
    remaining = testdb.query(models.ScheduledExamPackage).all()
    assert {p.external_id for p in remaining} == {past_id, archived_id}
    assert testdb.query(models.ScheduledExam).count() == exam_count
    detached = testdb.query(models.ScheduledExam).filter_by(
        scheduled_exam_package_dbid=None
    )
    assert {e.external_id for e in detached} == deleted_exam_ids
