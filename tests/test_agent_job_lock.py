import pytest

import ktp_controller.agent.job_lock as job_lock


@pytest.fixture(autouse=True)
def lock_path(tmp_path, mocker):
    path = tmp_path / "background-job.lock"
    mocker.patch.object(job_lock, "_FILEPATH", str(path))
    return path


def test_lock_cannot_be_taken_twice():
    with job_lock.try_acquire() as is_first_locked:
        with job_lock.try_acquire() as is_second_locked:
            assert (is_first_locked, is_second_locked) == (True, False)


def test_lock_is_free_after_release():
    with job_lock.try_acquire():
        pass

    with job_lock.try_acquire() as is_locked:
        assert is_locked is True
