import datetime

import pydantic
import pytest

import ktp_controller.scheduled_tasks


@pytest.mark.parametrize(
    ("payload", "expected_class", "expected_fields"),
    [
        pytest.param(
            {"kind": "immediate"},
            ktp_controller.scheduled_tasks.ImmediateTrigger,
            {},
            id="immediate",
        ),
        pytest.param(
            {"kind": "when_idle"},
            ktp_controller.scheduled_tasks.WhenIdleTrigger,
            {"not_before": None},
            id="when_idle_without_not_before",
        ),
        pytest.param(
            {"kind": "when_idle", "not_before": "2026-01-01T00:00:00+02:00"},
            ktp_controller.scheduled_tasks.WhenIdleTrigger,
            {
                "not_before": datetime.datetime(
                    2025, 12, 31, 22, 0, 0, tzinfo=datetime.UTC
                )
            },
            id="when_idle_with_not_before_normalized_to_utc",
        ),
    ],
)
def test_trigger_adapter_discriminates_kind(payload, expected_class, expected_fields):
    trigger = (
        ktp_controller.scheduled_tasks.ScheduledTaskTriggerAdapter.validate_python(
            payload
        )
    )

    assert isinstance(trigger, expected_class)
    for field, value in expected_fields.items():
        assert getattr(trigger, field) == value


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"kind": "not_a_real_kind"}, id="unknown_kind"),
        pytest.param(
            {"kind": "when_idle", "not_before": "2026-01-01T00:00:00"},
            id="naive_not_before_is_rejected",
        ),
    ],
)
def test_trigger_adapter_rejects_invalid_payload(payload):
    with pytest.raises(pydantic.ValidationError):
        ktp_controller.scheduled_tasks.ScheduledTaskTriggerAdapter.validate_python(
            payload
        )


def test_noop_task_payload_defaults_to_empty_message():
    payload = (
        ktp_controller.scheduled_tasks.ScheduledTaskPayloadAdapter.validate_python(
            {"type": "noop"}
        )
    )

    assert payload.type == ktp_controller.scheduled_tasks.ScheduledTaskType.NOOP
    assert payload.message == ""


def test_payload_adapter_rejects_unknown_type():
    with pytest.raises(pydantic.ValidationError):
        ktp_controller.scheduled_tasks.ScheduledTaskPayloadAdapter.validate_python(
            {"type": "not_a_real_type"}
        )
