# Standard library imports
import asyncio
import hashlib
import logging
import os
import os.path
import re
import typing

# Third-party imports
import httpx2

import ktp_controller.abitti2.naksu2

# Internal imports
import ktp_controller.abitti2.utils
import ktp_controller.agent.files
import ktp_controller.httpx2
import ktp_controller.utils

_LOGGER = logging.getLogger(__name__)


__all__ = [
    # Utils:
    "get_basic_auth",
    "get_abitti2_websock_url",
    # Abitti2 API commands:
    "get_current_abitti2_version",
    "change_student_access_code",
    "decrypt_exams",
    "upload_exam_package",
    "get_decrypted_exams",
    "start_decrypted_exams",
    "reset",
    "end_student_exam",
    "download_answers_file",
    "reset_last_audio",
]


# Constants:


ABITTI2_SUPERVISOR_USERNAME = "valvoja"


async def _get(path: str, **kwargs: typing.Any) -> httpx2.Response:
    host = ktp_controller.abitti2.naksu2.read_domain()
    url = ktp_controller.utils.get_url(host, path)

    kwargs["auth"] = (
        ABITTI2_SUPERVISOR_USERNAME,
        ktp_controller.abitti2.naksu2.read_supervisor_passphrase(),
    )

    return await ktp_controller.httpx2.get(url, **kwargs)


async def _post(path: str, **kwargs: typing.Any) -> httpx2.Response:
    kwargs.setdefault("json", {})

    kwargs["auth"] = (
        ABITTI2_SUPERVISOR_USERNAME,
        ktp_controller.abitti2.naksu2.read_supervisor_passphrase(),
    )

    host = ktp_controller.abitti2.naksu2.read_domain()
    url = ktp_controller.utils.get_url(host, path)

    return await ktp_controller.httpx2.post(url, **kwargs)


def get_basic_auth() -> dict[str, str]:
    return ktp_controller.utils.get_basic_auth(
        ABITTI2_SUPERVISOR_USERNAME,
        ktp_controller.abitti2.naksu2.read_supervisor_passphrase(),
    )


def get_abitti2_websock_url() -> str:
    return ktp_controller.utils.get_url(
        ktp_controller.abitti2.naksu2.read_domain(),
        "/ws/data",
        scheme="wss",
    )


# Abitti2 API commands:


async def get_current_abitti2_version() -> str:
    try:
        # Abitti2 1.26.0+
        response = await _get("/api/server-info")
        version: str = response.json()["version"]
    except httpx2.HTTPStatusError as http_error:
        if http_error.response.status_code != 404:
            raise
        # Pre Abitti2 1.26.0
        response = await _get("/api/version")
        version = response.json()["version"]

    version_match = re.match(r"^SERVER-v((\d+)\.(\d+)\.(\d+))$", version)
    if not version_match:
        raise RuntimeError("Abitti2 reported version in unexpected format", version)
    return version_match.group(1)


def __extract_security_code_from_response(
    response: dict[str, typing.Any],
) -> dict[str, str] | None:
    try:
        security_code = response["securityCode"]
        ktp_controller.abitti2.utils.validate_security_code(security_code)
    except (KeyError, ValueError):
        return None

    return typing.cast(dict[str, str], security_code)


async def change_student_access_code() -> dict[str, str] | None:
    response = await _post("/api/single-security-code")
    return __extract_security_code_from_response(response.json())


async def decrypt_exams(
    decrypt_code: str, **kwargs: typing.Any
) -> dict[str, typing.Any]:
    response = await _post(
        "/api/decrypt-exam", json={"decryptPassword": decrypt_code}, **kwargs
    )
    return typing.cast(dict[str, typing.Any], response.json())


async def upload_exam_package(
    exam_package_filepath: str, **kwargs: typing.Any
) -> list[str]:
    exam_package_filename = os.path.basename(exam_package_filepath)

    host = ktp_controller.abitti2.naksu2.read_domain()
    url = ktp_controller.utils.get_url(host, "/api/load-exam")

    with open(exam_package_filepath, "rb") as exam_package_file:
        kwargs["auth"] = (
            ABITTI2_SUPERVISOR_USERNAME,
            ktp_controller.abitti2.naksu2.read_supervisor_passphrase(),
        )
        kwargs["files"] = {
            "examZip": (
                exam_package_filename,
                exam_package_file,
                "application/zip",
            )
        }
        response = await ktp_controller.httpx2.post(url, **kwargs)
        return typing.cast(list[str], response.json())


async def get_decrypted_exams() -> list[dict[str, typing.Any]]:
    response = await _get("/api/exams")
    return typing.cast(list[dict[str, typing.Any]], response.json())


async def start_decrypted_exams() -> dict[str, typing.Any]:
    response = await _post("/api/start-exam")
    return typing.cast(dict[str, typing.Any], response.json())


async def prepare_exam_package(
    exam_package_filepath: str, decrypt_codes: typing.Iterable[str]
) -> set[str]:
    upload_result = await upload_exam_package(exam_package_filepath)
    exam_filenames = set(upload_result)

    decrypted_exam_filenames = set()
    had_invalid_decrypt_code = False

    for decrypt_code in decrypt_codes:
        retval = await decrypt_exams(decrypt_code)
        if retval["wrongPassword"]:
            _LOGGER.error("invalid decrypt code %r", decrypt_code)
            had_invalid_decrypt_code = True
            continue
        decrypted_exam_filenames.update(retval["mebs"])

    still_encrypted_exam_filenames = exam_filenames - decrypted_exam_filenames

    if len(still_encrypted_exam_filenames) > 0:
        raise RuntimeError(
            f"failed to decrypt {len(still_encrypted_exam_filenames)}/{len(exam_filenames)} exams",
            still_encrypted_exam_filenames,
        )

    if had_invalid_decrypt_code:
        _LOGGER.warning(
            "Encountered an invalid decrypt code, but all exams were "
            "decrypted nevertheless. So, something is crooked!"
        )

    return exam_filenames


async def reset() -> None:
    _LOGGER.info("Reseting Abitti2 with a dummy exam package...")
    await prepare_exam_package(
        ktp_controller.agent.files.DUMMY_EXAM_PACKAGE_FILEPATH, ["odotusaulakoe"]
    )
    await start_decrypted_exams()
    _LOGGER.info("Abitti2 was reset.")


async def end_student_exam(*, session_uuid: str, student_uuid: str) -> None:
    await _post(
        "/api/end-student-exam",
        json={"sessionUuid": session_uuid, "studentUuid": student_uuid},
    )


def _write_and_hash_chunk(
    dest_file: typing.IO[bytes], sha256sum: "hashlib._Hash", chunk: bytes
) -> None:
    dest_file.write(chunk)
    sha256sum.update(chunk)


async def download_answers_file(dest_filepath: str, **kwargs: typing.Any) -> str:
    sha256sum = hashlib.sha256()
    host = ktp_controller.abitti2.naksu2.read_domain()
    url = ktp_controller.utils.get_url(host, "/api/answers-zip/answers.meb")

    kwargs["auth"] = (
        ABITTI2_SUPERVISOR_USERNAME,
        ktp_controller.abitti2.naksu2.read_supervisor_passphrase(),
    )
    # Big enough that offloading each chunk to a worker thread (below) is
    # worth its overhead, even for a multi-gigabyte answers file.
    kwargs["chunk_size"] = 262144

    with ktp_controller.utils.open_atomic_write(
        dest_filepath,
        exclusive=True,
        do_makedirs=True,
    ) as dest_file:
        try:
            async for chunk in ktp_controller.httpx2.stream_read(url, **kwargs):
                # Writing to disk and hashing are blocking calls. Run them
                # in a worker thread so a large (or slowly-written-to-disk)
                # answers file can't starve the event loop and, with it,
                # unrelated tasks like the websocket keepalive to the API.
                await asyncio.to_thread(
                    _write_and_hash_chunk, dest_file, sha256sum, chunk
                )

        except httpx2.ConnectTimeout as connect_timeout:
            raise TimeoutError("Connect timed out.") from connect_timeout
        except (httpx2.ReadTimeout, httpx2.ReadError) as read_error:
            raise TimeoutError("Read timed out.") from read_error

    return sha256sum.hexdigest()


async def set_exam_session_permission_to_use_browsers(
    session_uuid: str, is_allowed_to_use_browsers: bool
) -> None:
    await _post(
        "/api/allow-all-browsers",
        json={"allow": is_allowed_to_use_browsers, "sessionUuid": session_uuid},
    )


async def reset_last_audio(student_uuid: str) -> None:
    await _post(
        "/api/reset-last-audio",
        json={"studentUuid": student_uuid},
    )
