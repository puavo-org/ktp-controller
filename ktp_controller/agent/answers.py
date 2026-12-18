# Standard library imports
import logging
import os.path
import pathlib
import time

# Internal imports
import ktp_controller.abitti2.client
import ktp_controller.agent.files
import ktp_controller.examomatic.client
import ktp_controller.utils

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "download_answers_file",
    "upload_answers_file",
]


def _write_archive_file(
    archive_filepath: str, file_exists_is_error: bool = True
) -> None:
    """Write a timestamped sentinel file to mark something as archived.

    Raises FileExistsError if the sentinel file already exists and file_exists_is_error is True.
    """
    utcnow_str = ktp_controller.utils.utcnow_str()

    if os.path.exists(archive_filepath):
        if file_exists_is_error:
            raise FileExistsError(archive_filepath)
        return

    with ktp_controller.utils.open_atomic_write(
        archive_filepath, exclusive=True, encoding="utf-8"
    ) as sentinel_file:
        sentinel_file.write(utcnow_str)
        sentinel_file.write("\n")


def _mark_dir_archived(
    dirpath: str | pathlib.Path, file_exists_is_error: bool = True
) -> None:
    _write_archive_file(
        os.path.join(dirpath, ".archived"), file_exists_is_error=file_exists_is_error
    )


def _mark_file_archived(
    filepath: str | pathlib.Path, file_exists_is_error: bool = True
) -> None:
    _write_archive_file(
        f"{filepath}.archived", file_exists_is_error=file_exists_is_error
    )


def _is_file_archived(filepath: str | pathlib.Path) -> bool:
    return os.path.exists(f"{filepath}.archived")


def _is_dir_archived(dirpath: str | pathlib.Path) -> bool:
    return os.path.exists(os.path.join(dirpath, ".archived"))


async def download_answers_file(
    *,
    exam_package_external_id: str,
    is_final: ktp_controller.examomatic.client.IsFinal,
) -> tuple[str, str]:
    """Download answers from Abitti2."""
    suffix = ktp_controller.utils.utcnow_str() + ("_final" if is_final else "")

    if is_final:
        existing_final_answers_file_paths = sorted(
            ktp_controller.agent.files.glob_local_filepath(
                ktp_controller.agent.files.LocalFilepathType.ANSWERS_FILE,
                exam_package_external_id,
                "*_final",
            )
        )
        if existing_final_answers_file_paths:
            final_answers_file_path = existing_final_answers_file_paths[0]
            _LOGGER.info(
                "Final answers for exam package %r has already been downloaded: %r",
                exam_package_external_id,
                final_answers_file_path,
            )
            if len(existing_final_answers_file_paths) > 1:
                _LOGGER.warning(
                    "Bizarre situation! There are multiple (%d) final answer files for exam package %r. Picking the first one (%r) and ignoring the rest.",
                    len(existing_final_answers_file_paths),
                    exam_package_external_id,
                    final_answers_file_path,
                )
            return final_answers_file_path, ktp_controller.utils.sha256(
                final_answers_file_path
            )

    answers_file_path = ktp_controller.agent.files.get_local_filepath(
        ktp_controller.agent.files.LocalFilepathType.ANSWERS_FILE,
        exam_package_external_id,
        suffix,
    )

    download_start_time_monotonic = time.monotonic()
    try:
        sha256sum = await ktp_controller.abitti2.client.download_answers_file(
            answers_file_path,
            timeout=(6.1, 200),
        )
    except TimeoutError:
        download_duration = time.monotonic() - download_start_time_monotonic
        _LOGGER.warning(
            "I tried to download answers file '%s' from Abitti2, "
            "but encountered timeout after %.1f seconds. Next I'll "
            "try to cleanup all rotated Naksu2 logs and then retry downloading.",
            answers_file_path,
            download_duration,
        )
        deleted_log_filepaths: set[str] = set()
        try:
            ktp_controller.abitti2.naksu2.cleanup_rotated_logs(
                deleted_log_filepaths=deleted_log_filepaths
            )
        except Exception as delete_logs_error:
            _LOGGER.error(
                "Failed to delete some of the rotated Naksu2 log files: %s",
                delete_logs_error,
            )
        else:
            _LOGGER.info(
                "Deleted %d rotated Naksu2 log files.", len(deleted_log_filepaths)
            )
        download_start_time_monotonic = time.monotonic()
        sha256sum = await ktp_controller.abitti2.client.download_answers_file(
            answers_file_path,
            timeout=(6.1, 200),
        )

    download_duration = time.monotonic() - download_start_time_monotonic

    _LOGGER.info(
        "Downloaded answers file '%s' from Abitti2 in %.1f seconds.",
        os.path.basename(answers_file_path),
        download_duration,
    )

    return answers_file_path, sha256sum


async def upload_answers_file(
    answers_file_path: str | pathlib.Path, is_re_upload: bool = False
) -> bool:
    pathobj = pathlib.Path(answers_file_path)
    pathobj.resolve()

    answers_file_path = str(pathobj)
    answers_file_size = pathobj.stat().st_size
    exam_package_external_id = pathobj.parent.name

    dirpath = os.path.dirname(answers_file_path)

    if not is_re_upload and _is_dir_archived(dirpath):
        return False

    if not is_re_upload and _is_file_archived(answers_file_path):
        return False

    if answers_file_size == 0:
        _LOGGER.warning("Empty answers file cannot be uploaded: %r", answers_file_path)
        return False

    if answers_file_path.endswith("_final.meb"):
        is_final = ktp_controller.examomatic.client.IsFinal.TRUE
    else:
        is_final = ktp_controller.examomatic.client.IsFinal.FALSE

    upload_start_time_monotonic = time.monotonic()

    _LOGGER.info("Uploading answers file %r to Exam-O-Matic...", answers_file_path)

    await ktp_controller.examomatic.client.upload_answers_file(
        exam_package_external_id=exam_package_external_id,
        filepath=answers_file_path,
        is_final=is_final,
        timeout=(60.1, 600),
    )

    upload_duration = time.monotonic() - upload_start_time_monotonic

    _LOGGER.info(
        "Uploaded answers file '%s' to Exam-O-Matic in %.1f seconds.",
        os.path.basename(answers_file_path),
        upload_duration,
    )

    try:
        _mark_file_archived(answers_file_path, file_exists_is_error=not is_re_upload)
    except Exception as exception:
        _LOGGER.warning(
            "Failed to mark answers file %r archived: %s", answers_file_path, exception
        )

    _LOGGER.info("Archived answers file %r.", os.path.basename(answers_file_path))

    if is_final:
        # If we successfully uploaded the final answers file, there's
        # no need to upload any intermediate answers. Mark the whole
        # answers directory as archived, including all answers files.
        for fp in ktp_controller.agent.files.glob_local_filepath(
            ktp_controller.agent.files.LocalFilepathType.ANSWERS_FILE,
            exam_package_external_id,
            "*",
        ):
            try:
                _mark_file_archived(fp, file_exists_is_error=False)
            except Exception as exception:
                _LOGGER.warning(
                    "Failed to mark answers file %r archived: %s", fp, exception
                )
        try:
            _mark_dir_archived(dirpath, file_exists_is_error=not is_re_upload)
        except Exception as exception:
            _LOGGER.warning(
                "Failed to mark answers directory %r archived: %s", dirpath, exception
            )

    exam_package_dirpath = ktp_controller.agent.files.get_local_dirpath(
        ktp_controller.agent.files.LocalFilepathType.EXAM_PACKAGE,
        exam_package_external_id,
    )

    try:
        _mark_dir_archived(exam_package_dirpath, file_exists_is_error=not is_re_upload)
    except Exception as exception:
        _LOGGER.warning(
            "Failed to mark exam package dir %r archived: %s",
            exam_package_dirpath,
            exception,
        )

    _LOGGER.info("Archived exam package directory %r.", exam_package_dirpath)

    return True
