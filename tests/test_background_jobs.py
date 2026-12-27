import datetime

import pydantic
import pytest

import ktp_controller.background_jobs as background_jobs


def test_when_normalizes_not_before_to_utc():
    when = background_jobs.WhenAdapter.validate_python(
        [{"idle": True}, "AND", {"not_before": "2026-01-01T00:00:00+02:00"}]
    )

    assert background_jobs.requires_idle(when)
    assert background_jobs.get_not_before(when) == datetime.datetime(
        2025, 12, 31, 22, 0, 0, tzinfo=datetime.UTC
    )


def test_when_without_idle():
    when = background_jobs.WhenAdapter.validate_python(
        [{"not_before": "2026-01-01T00:00:00Z"}]
    )

    assert not background_jobs.requires_idle(when)


@pytest.mark.parametrize(
    "when",
    [
        [],
        ["AND"],
        [{"idle": False}],
        [{"idle": True}, "OR", {"not_before": "2026-01-01T00:00:00Z"}],
        [{"idle": True}, {"not_before": "2026-01-01T00:00:00Z"}],
        [{"idle": True}, "AND"],
        [{"idle": True}, "AND", {"idle": True}],
        [{"not_before": "2026-01-01T00:00:00"}],
        [{"idle": True, "not_before": "2026-01-01T00:00:00Z"}],
    ],
)
def test_when_rejects_invalid_conditions(when):
    with pytest.raises(pydantic.ValidationError):
        background_jobs.WhenAdapter.validate_python(when)


def test_noop_job_defaults_to_empty_message():
    job = background_jobs.JobAdapter.validate_python({"type": "noop"})

    assert job.args.message == ""


@pytest.mark.parametrize(
    "job",
    [
        {"type": "not_a_real_type"},
        {"args": {}},
        {"type": "install-abitti2"},
        {"type": "noop", "args": {"version": "latest"}},
    ],
)
def test_job_adapter_rejects_invalid_job(job):
    with pytest.raises(pydantic.ValidationError):
        background_jobs.JobAdapter.validate_python(job)


@pytest.mark.parametrize(
    ("version", "expected_version"),
    [("latest", "latest"), ("1.42.0", "v1.42.0"), ("v1.42.0", "v1.42.0")],
)
def test_install_abitti2_job(version, expected_version):
    job = background_jobs.JobAdapter.validate_python(
        {"type": "install-abitti2", "args": {"version": version}}
    )

    assert job.args.version == expected_version


@pytest.mark.parametrize("version", ["", "newest", "1.42", "v1.42.0 --force"])
def test_install_abitti2_job_rejects_bad_version(version):
    with pytest.raises(pydantic.ValidationError):
        background_jobs.JobAdapter.validate_python(
            {"type": "install-abitti2", "args": {"version": version}}
        )
