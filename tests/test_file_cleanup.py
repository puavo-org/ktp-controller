import datetime
import os.path
import pathlib

import ktp_controller.agent.files
import ktp_controller.utils

_EXAM_PACKAGE_EXTERNAL_IDS = [
    "8ee699fd-5183-4602-a081-8050194a2417",
    "711aee38-7a1f-43ed-a73e-8ebe2c083502",
    "0f0e003e-7619-4fe1-88e6-dfbf799c43e8",
    "a1fd78a4-fbb4-4e75-8939-ba20306c1724",
    "197c43e5-4635-49b4-ac0f-e805f44f292d",
    "c38c9bef-1533-4117-a369-47face03613e",
    "20141293-7241-40f3-a35a-dd2abfd3c870",
]


def _find_all_filepaths(basedir):
    filepaths = []
    for dirpath, _, filenames in os.walk(basedir):
        filepaths.extend(os.path.join(dirpath, filename) for filename in filenames)
    return filepaths


def _find_all_dirpaths(basedir):
    dirpaths = []
    for dirpath, dirnames, _ in os.walk(basedir):
        dirpaths.extend(os.path.join(dirpath, dirname) for dirname in dirnames)
    return dirpaths


def test_cleanup_old_answers_files(testdir):
    basedir = os.path.join(
        testdir,
        f"test_cleanup_old_answers_files_{ktp_controller.utils.utcnow_str()}.d",
    )

    # Monkey-patch for testing purposes.
    ktp_controller.agent.files.ANSWERS_FILE_DIR = os.path.join(basedir, "answers-files")

    # One exam package per week, most recent first.
    exam_package_external_ids = _EXAM_PACKAGE_EXTERNAL_IDS

    for weeks_ago, exam_package_external_id in enumerate(exam_package_external_ids):
        dt = ktp_controller.utils.utcnow() - datetime.timedelta(weeks=weeks_ago)
        is_final = bool(weeks_ago % 2)
        suffix = ktp_controller.utils.strfdt(dt) + ("_final" if is_final else "")
        answers_file_path = ktp_controller.agent.files.get_local_filepath(
            ktp_controller.agent.files.LocalFilepathType.ANSWERS_FILE,
            exam_package_external_id,
            suffix,
        )
        pathlib.Path(answers_file_path).touch()

    answers_file_paths_BEFORE_cleanup = _find_all_filepaths(basedir)

    # 7 exam packages, each have one answers file
    assert len(answers_file_paths_BEFORE_cleanup) == len(exam_package_external_ids)
    assert {
        pathlib.Path(p).parent.name for p in answers_file_paths_BEFORE_cleanup
    } == set(exam_package_external_ids)

    ktp_controller.agent.files.cleanup_old_answers_files()

    answers_file_paths_AFTER_cleanup = _find_all_filepaths(basedir)

    # After cleanup, only answers from the last two weeks are left.
    assert len(answers_file_paths_AFTER_cleanup) == 2
    assert {
        pathlib.Path(p).parent.name for p in answers_file_paths_AFTER_cleanup
    } == set(exam_package_external_ids[:2])


def test_cleanup_every_other_archived_nonfinal_answers_file(testdir):
    basedir = os.path.join(
        testdir,
        f"test_cleanup_every_other_archived_nonfinal_answers_file_{ktp_controller.utils.utcnow_str()}.d",
    )

    # Monkey-patch for testing purposes.
    ktp_controller.agent.files.ANSWERS_FILE_DIR = os.path.join(basedir, "answers-files")

    exam_package_external_id_1, exam_package_external_id_2 = _EXAM_PACKAGE_EXTERNAL_IDS[
        :2
    ]

    def _touch_answers_file(exam_package_external_id, weeks_ago, *, is_final, archived):
        dt = ktp_controller.utils.utcnow() - datetime.timedelta(weeks=weeks_ago)
        suffix = ktp_controller.utils.strfdt(dt) + ("_final" if is_final else "")
        answers_file_path = ktp_controller.agent.files.get_local_filepath(
            ktp_controller.agent.files.LocalFilepathType.ANSWERS_FILE,
            exam_package_external_id,
            suffix,
        )
        pathlib.Path(answers_file_path).touch()
        if archived:
            pathlib.Path(f"{answers_file_path}.archived").touch()
        return answers_file_path

    # Exam package 1: 5 archived, non-final answers files (oldest to
    # most recent: weeks_ago 4, 3, 2, 1, 0), plus one archived final
    # file and one fresh (non-archived) non-final file, neither of
    # which should ever be touched.
    nonfinal_archived_paths = [
        _touch_answers_file(
            exam_package_external_id_1, weeks_ago, is_final=False, archived=True
        )
        for weeks_ago in (4, 3, 2, 1, 0)
    ]
    final_path = _touch_answers_file(
        exam_package_external_id_1, 10, is_final=True, archived=True
    )
    fresh_nonarchived_path = _touch_answers_file(
        exam_package_external_id_1, 0.5, is_final=False, archived=False
    )

    # Exam package 2: 2 archived, non-final answers files, to verify
    # pairing happens independently per exam package directory.
    exam_package_2_paths = [
        _touch_answers_file(
            exam_package_external_id_2, weeks_ago, is_final=False, archived=True
        )
        for weeks_ago in (1, 0)
    ]

    deleted_paths: set[str] = set()
    ktp_controller.agent.files.cleanup_every_other_archived_nonfinal_answers_file(
        deleted_paths=deleted_paths
    )

    # Exam package 1: oldest of each of the two pairs (weeks_ago 4 and
    # 2) is deleted, the newer of each pair (weeks_ago 3 and 1) and the
    # unpaired most recent file (weeks_ago 0) survive.
    assert deleted_paths == {
        nonfinal_archived_paths[0],  # weeks_ago 4
        nonfinal_archived_paths[2],  # weeks_ago 2
        exam_package_2_paths[0],  # weeks_ago 1
    }

    surviving_paths = set(_find_all_filepaths(basedir))

    for deleted_path in deleted_paths:
        assert deleted_path not in surviving_paths
        assert f"{deleted_path}.archived" not in surviving_paths

    for untouched_path in (
        nonfinal_archived_paths[1],  # weeks_ago 3
        nonfinal_archived_paths[3],  # weeks_ago 1
        nonfinal_archived_paths[4],  # weeks_ago 0, unpaired
        final_path,
        fresh_nonarchived_path,
        exam_package_2_paths[1],  # weeks_ago 0, unpaired
    ):
        assert untouched_path in surviving_paths


def test_cleanup_old_archived_exam_package_dirs(testdir):
    basedir = os.path.join(
        testdir,
        f"test_cleanup_old_archived_exam_package_dirs_{ktp_controller.utils.utcnow_str()}.d",
    )

    # Monkey-patch for testing purposes.
    ktp_controller.agent.files._EXAM_PACKAGE_DIR = os.path.join(
        basedir, "exam-packages"
    )

    # One exam package per day, most recent first.
    exam_package_external_ids = _EXAM_PACKAGE_EXTERNAL_IDS

    for days_ago, exam_package_external_id in enumerate(exam_package_external_ids):
        dt = ktp_controller.utils.utcnow() - datetime.timedelta(days=days_ago)
        is_archived = (
            days_ago < 6
        )  # The oldest is not archived, expect it to not get deleted.
        exam_package_dirpath = ktp_controller.agent.files.get_local_dirpath(
            ktp_controller.agent.files.LocalFilepathType.EXAM_PACKAGE,
            exam_package_external_id,
        )
        if is_archived:
            with open(
                pathlib.Path(os.path.join(exam_package_dirpath, ".archived")),
                "w",
                encoding="utf-8",
            ) as archive_file:
                archive_file.write(ktp_controller.utils.strfdt(dt))
                archive_file.write("\n")

    exam_package_paths_BEFORE_cleanup = _find_all_dirpaths(basedir)
    exam_package_paths_BEFORE_cleanup.pop(0)  # The root dir is not interesting.

    # 7 exam packages
    assert len(exam_package_paths_BEFORE_cleanup) == len(exam_package_external_ids) == 7
    assert {pathlib.Path(p).name for p in exam_package_paths_BEFORE_cleanup} == set(
        exam_package_external_ids
    )

    deleted_exam_package_dirpaths = set()
    ktp_controller.agent.files.cleanup_archived_dirs(
        basedirpath=ktp_controller.agent.files._EXAM_PACKAGE_DIR,
        deleted_paths=deleted_exam_package_dirpaths,
    )
    deleted_exam_package_external_ids = {
        os.path.basename(dp) for dp in deleted_exam_package_dirpaths
    }
    assert deleted_exam_package_external_ids == set(exam_package_external_ids) - {
        exam_package_external_ids[0],
        exam_package_external_ids[-1],
    }  # Latest should not be deleted.

    exam_package_paths_AFTER_cleanup = _find_all_dirpaths(basedir)
    exam_package_paths_AFTER_cleanup.pop(0)  # The root dir is not interesting.

    # After cleanup
    # - the latest exam package still exists because archiving does not cleanup recently archived packages
    # - the oldest exam package still exists because it was not archived at all
    assert len(exam_package_paths_AFTER_cleanup) == 2
    assert {pathlib.Path(p).name for p in exam_package_paths_AFTER_cleanup} == {
        exam_package_external_ids[0],
        exam_package_external_ids[-1],
    }


def test_find_archived_dirs_ignores_sentinel_removed_after_glob(testdir, monkeypatch):
    basedir = os.path.join(
        testdir,
        f"test_find_archived_dirs_ignores_sentinel_removed_after_glob_{ktp_controller.utils.utcnow_str()}.d",
    )

    exam_package_external_id = _EXAM_PACKAGE_EXTERNAL_IDS[0]
    exam_package_dirpath = pathlib.Path(basedir, exam_package_external_id)
    exam_package_dirpath.mkdir(parents=True)

    sentinel_filepath = exam_package_dirpath / ".archived"
    dt = ktp_controller.utils.utcnow() - datetime.timedelta(days=2)
    sentinel_filepath.write_text(
        ktp_controller.utils.strfdt(dt) + "\n", encoding="utf-8"
    )

    # Simulate the sentinel file (and its directory) disappearing
    # between glob()'s directory listing and the subsequent open()
    # call, by making _get_archived_dirpath raise as if the file was
    # already gone.
    real_get_archived_dirpath = ktp_controller.agent.files._get_archived_dirpath

    def _get_archived_dirpath_simulating_race(archive_filepath):
        if pathlib.Path(archive_filepath) == sentinel_filepath:
            raise FileNotFoundError(archive_filepath)
        return real_get_archived_dirpath(archive_filepath)

    monkeypatch.setattr(
        ktp_controller.agent.files,
        "_get_archived_dirpath",
        _get_archived_dirpath_simulating_race,
    )

    exceptions: list[Exception] = []
    archived_dirs = list(
        ktp_controller.agent.files.find_archived_dirs(
            basedirpath=basedir,
            exceptions=exceptions,
        )
    )

    # The vanished sentinel is silently skipped: it's not yielded for
    # deletion and it's not recorded as a failure.
    assert archived_dirs == []
    assert exceptions == []


def test_delete_exam_files_removes_fresh_and_archived_files_alike(testdir):
    basedir = os.path.join(
        testdir,
        f"test_delete_exam_files_removes_fresh_and_archived_files_alike_{ktp_controller.utils.utcnow_str()}.d",
    )

    # Monkey-patch for testing purposes.
    ktp_controller.agent.files._EXAM_FILE_DIR = os.path.join(basedir, "exam-files")

    fresh_exam_file_path = ktp_controller.agent.files.get_local_filepath(
        ktp_controller.agent.files.LocalFilepathType.EXAM_FILE,
        _EXAM_PACKAGE_EXTERNAL_IDS[0],
        "fresh",
    )
    pathlib.Path(fresh_exam_file_path).write_bytes(b"fresh")

    archived_exam_file_path = ktp_controller.agent.files.get_local_filepath(
        ktp_controller.agent.files.LocalFilepathType.EXAM_FILE,
        _EXAM_PACKAGE_EXTERNAL_IDS[1],
        "archived",
    )
    pathlib.Path(archived_exam_file_path).write_bytes(b"archived")
    archived_sentinel_filepath = pathlib.Path(f"{archived_exam_file_path}.archived")
    archived_sentinel_filepath.write_text(
        ktp_controller.utils.strfdt(ktp_controller.utils.utcnow()) + "\n",
        encoding="utf-8",
    )

    assert len(_find_all_filepaths(basedir)) == 3  # fresh + archived + sentinel

    deleted_paths = set()
    delete_count = ktp_controller.agent.files.delete_exam_files(
        deleted_paths=deleted_paths
    )

    assert delete_count == 3
    assert {os.path.basename(p) for p in deleted_paths} == {
        os.path.basename(fresh_exam_file_path),
        os.path.basename(archived_exam_file_path),
        archived_sentinel_filepath.name,
    }
    assert _find_all_filepaths(basedir) == []


def test_delete_exam_package_files_removes_fresh_and_archived_files_alike(testdir):
    basedir = os.path.join(
        testdir,
        f"test_delete_exam_package_files_removes_fresh_and_archived_files_alike_{ktp_controller.utils.utcnow_str()}.d",
    )

    # Monkey-patch for testing purposes.
    ktp_controller.agent.files._EXAM_PACKAGE_DIR = os.path.join(
        basedir, "exam-packages"
    )

    fresh_exam_package_path = ktp_controller.agent.files.get_local_filepath(
        ktp_controller.agent.files.LocalFilepathType.EXAM_PACKAGE,
        _EXAM_PACKAGE_EXTERNAL_IDS[0],
        "fresh",
    )
    pathlib.Path(fresh_exam_package_path).write_bytes(b"fresh")

    archived_exam_package_path = ktp_controller.agent.files.get_local_filepath(
        ktp_controller.agent.files.LocalFilepathType.EXAM_PACKAGE,
        _EXAM_PACKAGE_EXTERNAL_IDS[1],
        "archived",
    )
    pathlib.Path(archived_exam_package_path).write_bytes(b"archived")
    archived_dir_sentinel_filepath = pathlib.Path(
        os.path.dirname(archived_exam_package_path), ".archived"
    )
    archived_dir_sentinel_filepath.write_text(
        ktp_controller.utils.strfdt(ktp_controller.utils.utcnow()) + "\n",
        encoding="utf-8",
    )

    assert len(_find_all_filepaths(basedir)) == 3  # fresh + archived + dir sentinel

    deleted_paths = set()
    delete_count = ktp_controller.agent.files.delete_exam_package_files(
        deleted_paths=deleted_paths
    )

    assert delete_count == 3
    assert {os.path.basename(p) for p in deleted_paths} == {
        os.path.basename(fresh_exam_package_path),
        os.path.basename(archived_exam_package_path),
        ".archived",
    }
    assert _find_all_filepaths(basedir) == []
