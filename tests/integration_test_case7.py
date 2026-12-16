# Standard library imports
import asyncio
import datetime
import time

# Third-party imports
# Internal imports
import ktp_controller.abitti2.client
import ktp_controller.abitti2.naksu2
import ktp_controller.api.client
import ktp_controller.examomatic.client
import ktp_controller.messages
import ktp_controller.schemas
from ktp_controller import VERSION

# Relative imports
from .utils import (
    assert_abitti2_running_exams,
    assert_all_answer_uploads_are_successful,
    assert_clean_start,
    assert_exam_scheduling_and_download,
    assert_last_status_report_has_abitti2_domain,
    assert_last_status_report_student_matches,
    assert_scheduled_exam_package_gets_started,
    assert_scheduled_exam_package_state_is,
    assert_student_access_code_is,
)

# Test functions are and must be executed sequentially. In unit tests,
# it's not a good idea to build tests which depend on each other, but
# this is integration test scenario, and pytest is just a neat way to
# run them too. So, each test function is a sequential step in the
# testrun.


def test_clean_start(testrunstate):
    testrunstate.student_access_code = assert_clean_start()


def test_invigilator_can_log_into_wui(invigilator):
    last_status_report = asyncio.run(ktp_controller.api.client.get_last_status_report())

    invigilator.load()
    invigilator.login(
        username=last_status_report["abitti2"]["supervisor_username"],
        password=last_status_report["abitti2"]["supervisor_passphrase"],
    )
    invigilator.go_to_landing_page()

    # Quick, basic sanity checks that the real WUI is up and showing
    # real data, not an exhaustive functional test of the landing
    # page (see test_wui_landing_route.py for that). String-based
    # checking against the raw page source, same reasoning as
    # assert_last_status_report_does_not_contain_student_names below:
    # holds even if the markup around these values changes.
    assert (
        ktp_controller.abitti2.naksu2.read_domain() in invigilator.browser.page_source
    )
    assert VERSION in invigilator.browser.page_source


def test_student1_take_waiting_lobby_exam(student1, testrunstate):
    student1.load()
    student1.start_exam(
        exam_uuid="390e7988-ff0e-42b4-a2e6-d13a969e7103",
        exam_title="Odotusaulakoe",
        access_code=testrunstate.student_access_code,
    )
    student1.end_exam()


def test_student2_take_waiting_lobby_exam_but_do_not_end_it(student2, testrunstate):
    student2.load()
    student2.start_exam(
        exam_uuid="390e7988-ff0e-42b4-a2e6-d13a969e7103",
        exam_title="Odotusaulakoe",
        access_code=testrunstate.student_access_code,
    )


def test_exam_package_is_scheduled_and_downloaded(utcnow):
    assert_exam_scheduling_and_download(
        exam_title="Integraatiotestikoe1",
        seconds_until_start=60,
        duration_seconds=90,
        lock_time_duration_seconds=30,
        expected_ack_count=1,
        utcnow=utcnow,
    )


def test_last_status_report_has_abitti2_domain():
    assert_last_status_report_has_abitti2_domain()


def test_exam_package_gets_started(testrunstate):
    testrunstate.scheduled_exam_package1 = assert_scheduled_exam_package_gets_started(
        "Integraatiotestikoe1"
    )


def test_student_access_code_is_NOT_changed_when_exam_package_is_started(
    testrunstate,
):
    testrunstate.student_access_code = assert_student_access_code_is("1234", "xx")


def test_student1_take_scheduled_exam(student1, testrunstate):
    student1.relogin()  # Exam has changed, relogin is needed.
    student1.start_exam(
        exam_uuid="c574f93a-ac4d-4441-8679-ca47e565fb7b",
        exam_title="Integraatiotestikoe1",
        access_code=testrunstate.student_access_code,
        expect_exam_instructions=False,  # Already seen in this browsing session, Abitti2 seems to show it only once.
    )
    student1.end_exam()


def test_student2_take_scheduled_exam_but_do_not_end_it(student2, testrunstate):
    student2.relogin()  # Exam has changed, relogin is needed.
    student2.start_exam(
        exam_uuid="c574f93a-ac4d-4441-8679-ca47e565fb7b",
        exam_title="Integraatiotestikoe1",
        access_code=testrunstate.student_access_code,
        expect_exam_instructions=False,  # Already seen in this browsing session, Abitti2 seems to show it only once.
    )


def test_exam_package_does_not_get_stopped_until_student2_ends_exam(
    student2, testrunstate, utcnow
):
    until_scheduled_end = (
        datetime.datetime.fromisoformat(
            testrunstate.scheduled_exam_package1["end_time"]
        )
        - utcnow
    ).total_seconds()
    time.sleep(until_scheduled_end + 10)

    testrunstate.scheduled_exam_package1 = assert_scheduled_exam_package_state_is(
        "running",
        external_id=testrunstate.scheduled_exam_package1["external_id"],
        wait=0,
    )

    student2.end_exam()

    testrunstate.scheduled_exam_package1 = assert_scheduled_exam_package_state_is(
        "stopped",
        external_id=testrunstate.scheduled_exam_package1["external_id"],
        wait=60,
    )


def test_exam_package_gets_archived(testrunstate):
    testrunstate.scheduled_exam_package1 = assert_scheduled_exam_package_state_is(
        "archived",
        external_id=testrunstate.scheduled_exam_package1["external_id"],
        wait=90,
    )
    assert asyncio.run(ktp_controller.api.client.get_current_exam_package()) is None


def test_all_answer_uploads_are_successful():
    assert_all_answer_uploads_are_successful()


def test_odotusaulakoe_is_running_again():
    assert_abitti2_running_exams(
        lambda running_exams: "Odotusaulakoe" in running_exams, wait=30
    )


def test_student1_disconnects_mid_exam(student1, testrunstate):
    student1.relogin()
    student1.start_exam(
        exam_uuid="390e7988-ff0e-42b4-a2e6-d13a969e7103",
        exam_title="Odotusaulakoe",
        access_code=testrunstate.student_access_code,
        expect_exam_instructions=False,  # Already seen in this browsing session, Abitti2 seems to show it only once.
    )
    student1.disconnect()

    testrunstate.disconnected_student = assert_last_status_report_student_matches(
        lambda student: (
            ktp_controller.schemas.StudentFlag.DISCONNECTED in student["flags"]
        ),
        wait=120,
    )


def test_ending_exam_of_disconnected_student_is_accepted_by_abitti2(testrunstate):
    # Abitti2 now accepts ending a disconnected student's exam
    # session individually (confirmed manually: end_student_exam()
    # returns 204 for a disconnected student). That contradicts the
    # assumption the WUI's "End exam" button relies on
    # (student_list_table.html.j2 disables it for a disconnected
    # student) and the 409 that __stop_current_exam_package has to
    # tolerate when stopping a whole exam package - the WUI's
    # button-disabling condition should be revisited as a followup.
    #
    # An earlier version of this test asserted the opposite and still
    # "passed", because it only checked that *some* status report
    # still contained the student - a condition the very first
    # (stale) report polled already satisfies, before the command
    # could possibly have taken effect. Waiting for the student's
    # has_finished to actually become true (rather than merely
    # waiting for a "newer" report, which can still land before
    # Abitti2's own status has propagated) is what actually observes
    # the command's outcome.
    disconnected_student = testrunstate.disconnected_student

    asyncio.run(
        ktp_controller.api.client.async_command(
            ktp_controller.messages.Command.END_STUDENT_EXAM,
            session_uuid=disconnected_student["session_uuid"],
            student_uuid=disconnected_student["uuid"],
        )
    )

    ended_student = assert_last_status_report_student_matches(
        lambda student: (
            student["uuid"] == disconnected_student["uuid"] and student["has_finished"]
        ),
        wait=60,
    )
    assert ended_student["flags"] == []
