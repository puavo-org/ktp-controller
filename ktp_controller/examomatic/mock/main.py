# Standard library imports
import argparse
import asyncio
import contextlib
import copy
import datetime
import hashlib
import logging
import os
import signal
import typing
import urllib.parse
import uuid
from typing import Annotated, Any

# Third-party imports
import fastapi
import fastapi.responses
import pydantic
import uvicorn

import ktp_controller.pydantic
import ktp_controller.schemas
import ktp_controller.utils

# Internal imports
from ktp_controller import VERSION

from .koejajaka_token import create_koejajaka_token, get_jwks
from .utils import get_exam_filepath, get_synthetic_exam_info

__all__ = [
    # Constants:
    "APP",
    # Interface:
    "run",
]


# Constants:

_LOGGER = logging.getLogger(__name__)

# The ids of the refresh_exams messages, which Agent repeats in its
# acks. Only those sent because of scheduling are counted, because the
# integration tests expect one for each scheduling.
_SCHEDULED_REFRESH_EXAMS_ID = 1
_LOCKED_REFRESH_EXAMS_ID = 2


@contextlib.asynccontextmanager
async def _lifespan(app: fastapi.FastAPI) -> typing.AsyncIterator[None]:
    _LOGGER.info("Starting...")
    app.state.is_running = True
    yield
    app.state.is_running = False
    _LOGGER.info("Stopping...")


def _check_domain(domain: str) -> None:
    # For safety and user-friendlyness, user wanting to use this
    # Exam-O-Matic mock needs to explicitly claim it.
    if domain not in ("integration.test", "dev-run.invalid"):
        raise fastapi.HTTPException(400, detail="unaccepted domain")


APP = fastapi.FastAPI(lifespan=_lifespan)
APP.state.exam_info = None
APP.state.do_send_refresh_exams = False
# When the scheduled exam package gets locked, None if there is no
# locking to tell about.
APP.state.pending_lock_time = None
APP.state.is_running = False
APP.state.status_reports = []
APP.state.pong_count = 0
APP.state.ack_count = 0
APP.state.refresh_exams_count = 0
APP.state.requests = []


@APP.middleware("http")
async def request_counter(
    request: fastapi.Request,
    call_next: typing.Callable[[fastapi.Request], typing.Awaitable[fastapi.Response]],
) -> fastapi.Response:
    path = urllib.parse.urlparse(str(request.url)).path
    response = await call_next(request)
    APP.state.requests.append((path, response.status_code))
    return response


@APP.get(
    "/.well-known/jwks.json",
    response_model=None,
    status_code=200,
)
async def _get_jwks() -> dict[str, Any]:
    return get_jwks()


class _CreateKoejajakaTokenData(ktp_controller.pydantic.BaseModel):
    ktpc_user_role: ktp_controller.schemas.UserRole = (
        ktp_controller.schemas.UserRole.INVIGILATOR
    )
    ktpc_user_id: Annotated[int, pydantic.Field(strict=True, ge=1)] = 12345


@APP.post(
    "/mock/create_koejajaka_token",
    response_model=None,
    status_code=200,
)
async def _create_koejajaka_token(
    data: _CreateKoejajakaTokenData,
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> dict[str, str]:
    _check_domain(domain)
    return {
        "token": create_koejajaka_token(
            ktpc_user_role=data.ktpc_user_role, ktpc_user_id=data.ktpc_user_id
        )
    }


@APP.get(
    "/v1/exams/raw_file",
    response_model=None,
    status_code=200,
)
async def _get_exam_file_stream(
    domain: str,
    hostname: str,
    server_id: str = fastapi.Query(..., alias="id"),
    sha256sum: ktp_controller.pydantic.StrictSHA256String = fastapi.Query(
        ..., alias="hash"
    ),
) -> fastapi.responses.StreamingResponse:
    _check_domain(domain)
    return fastapi.responses.StreamingResponse(
        ktp_controller.utils.bytes_stream(get_exam_filepath(sha256sum)),
        media_type="application/zip",
    )


class _Schedule(ktp_controller.pydantic.BaseModel):
    id_: pydantic.StrictStr = pydantic.Field(..., alias="id")
    exam_title: pydantic.StrictStr
    file_name: pydantic.StrictStr
    file_size: Annotated[int, pydantic.Field(strict=True, ge=0)]
    file_sha256: pydantic.StrictStr
    file_uuid: pydantic.StrictStr
    decrypt_code: pydantic.StrictStr
    start_time: ktp_controller.pydantic.DateTime
    end_time: ktp_controller.pydantic.DateTime
    exam_modified_at: ktp_controller.pydantic.DateTime
    schedule_modified_at: ktp_controller.pydantic.DateTime
    school_name: pydantic.StrictStr
    server_id: list[Annotated[int, pydantic.Field(strict=True, ge=1)]]
    is_retake: pydantic.StrictBool
    retake_participants: Annotated[int, pydantic.Field(strict=True, ge=0)]


class _Package(ktp_controller.pydantic.BaseModel):
    id_: pydantic.StrictStr = pydantic.Field(..., alias="id")
    start_time: ktp_controller.pydantic.DateTime
    end_time: ktp_controller.pydantic.DateTime
    lock_time: ktp_controller.pydantic.DateTime
    schedules: list[pydantic.StrictStr]
    locked: pydantic.StrictBool
    server_id: Annotated[int, pydantic.Field(strict=True, ge=1)]
    estimated_total_size: Annotated[int, pydantic.Field(strict=True, ge=0)]


class _ExamInfo(ktp_controller.pydantic.BaseModel):
    schedules: list[_Schedule]
    packages: dict[str, _Package]
    request_id: pydantic.StrictStr


class _SetExamInfoData(ktp_controller.pydantic.BaseModel):
    exam_title: pydantic.StrictStr
    start_time: ktp_controller.pydantic.DateTime
    duration_seconds: Annotated[int, pydantic.Field(strict=True, ge=1)]
    lock_time_duration_seconds: Annotated[int, pydantic.Field(strict=True, ge=1)]
    number_of_duplicates: Annotated[int, pydantic.Field(strict=True, ge=0)] = 0


@APP.post(
    "/mock/set_exam_info",
    response_model=None,
    status_code=200,
)
async def _mock_set_exam_info(
    data: _SetExamInfoData,
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> None:
    _check_domain(domain)

    exam_info = get_synthetic_exam_info(
        start_time=data.start_time,
        duration=datetime.timedelta(seconds=data.duration_seconds),
        lock_time_duration=datetime.timedelta(seconds=data.lock_time_duration_seconds),
        exam_title=data.exam_title,
        server_id=server_id,
        number_of_duplicates=data.number_of_duplicates,
    )

    APP.state.exam_info = exam_info
    APP.state.do_send_refresh_exams = True

    lock_time = data.start_time - datetime.timedelta(
        seconds=data.lock_time_duration_seconds
    )
    APP.state.pending_lock_time = (
        lock_time if lock_time > ktp_controller.utils.utcnow() else None
    )


@APP.post(
    "/mock/get_state",
    response_model=dict[str, Any],
    status_code=200,
)
async def _mock_get_state(
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> dict[str, Any]:
    _check_domain(domain)

    state: dict[str, Any] = APP.state._state
    return state


@APP.get(
    "/v2/schedules/exam_packages",
    response_model=_ExamInfo,
    status_code=200,
)
async def _get_exam_info(
    domain: str, hostname: str, server_id: int = fastapi.Query(..., alias="id")
) -> dict[str, Any]:
    utcnow = ktp_controller.utils.utcnow()

    _check_domain(domain)

    if APP.state.exam_info is None:
        raise fastapi.HTTPException(404)

    exam_info: dict[str, Any] = copy.deepcopy(APP.state.exam_info)

    exam_info["request_id"] = (
        f"{domain} {hostname} {server_id} {utcnow.isoformat()} {uuid.uuid4()!s}"
    )
    for p in exam_info["packages"].values():
        p["locked"] = utcnow >= datetime.datetime.fromisoformat(p["lock_time"])

    return exam_info


@APP.post(
    "/v1/servers/status_update",
    response_model=None,
    status_code=200,
)
async def _send_status_report(
    request: ktp_controller.schemas.StatusReport,
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> None:
    _check_domain(domain)

    APP.state.status_reports.append(request.model_dump())


@APP.post(
    "/v1/answers/upload",
    response_model=None,
    status_code=200,
)
def _upload_answers_file(
    *,
    answers_file: Annotated[fastapi.UploadFile, fastapi.File()],
    file_sha256: Annotated[str, fastapi.Form()],
    file_size: Annotated[int, fastapi.Form()],
    package_id: Annotated[str, fastapi.Form()],
    is_final: Annotated[str, fastapi.Form()],
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> None:
    _check_domain(domain)

    if answers_file.size != file_size:
        raise fastapi.HTTPException(
            400,
            detail=f"incorrect file_size, expected {answers_file.size}, got {file_size}",
        )

    expected_sha256 = hashlib.sha256(answers_file.file.read()).hexdigest()
    if expected_sha256 != file_sha256:
        raise fastapi.HTTPException(
            400,
            detail=f"incorrect file_sha256, expected {expected_sha256}, got {file_sha256}",
        )

    if is_final not in ("false", "true", "unknown"):
        raise fastapi.HTTPException(400, detail=f"incorrect is_final: {is_final!r}")


async def _play_ping_pong_with_ktp_controller(websock: fastapi.WebSocket) -> None:
    async for message in websock.iter_json():
        if message["type"] == "ping":
            APP.state.pong_count += 1
            await websock.send_json({"type": "pong", "id": 1})
            _LOGGER.info(
                "Responded successfully to ping #%d with pong.", APP.state.pong_count
            )
            continue
        if message["type"] == "ack":
            if message["id"] == _SCHEDULED_REFRESH_EXAMS_ID:
                APP.state.ack_count += 1
            _LOGGER.info("Received ack: %s", message)
            continue
        _LOGGER.warning("Received and ignored unknown message: %s", message)


async def _send_refresh_exams(websock: fastapi.WebSocket) -> None:
    while APP.state.is_running:
        if APP.state.do_send_refresh_exams:
            APP.state.do_send_refresh_exams = False
            APP.state.refresh_exams_count += 1
            await websock.send_json(
                {"type": "refresh_exams", "id": _SCHEDULED_REFRESH_EXAMS_ID}
            )
            _LOGGER.info("Sent refresh_exams #%d.", APP.state.refresh_exams_count)
        if (
            APP.state.pending_lock_time is not None
            and ktp_controller.utils.utcnow() >= APP.state.pending_lock_time
        ):
            APP.state.pending_lock_time = None
            await websock.send_json(
                {"type": "refresh_exams", "id": _LOCKED_REFRESH_EXAMS_ID}
            )
            _LOGGER.info("Sent refresh_exams, an exam package got locked.")
        await asyncio.sleep(1)


@APP.websocket("/servers/ers_connection")
async def _ktp_controller_websocket(
    websock: fastapi.WebSocket,
    domain: str,
    hostname: str,
    server_id: int = fastapi.Query(..., alias="id"),
) -> None:
    try:
        _check_domain(domain)
    except fastapi.exceptions.HTTPException as e:
        await websock.close(1008, e.detail)

    await websock.accept()

    async with asyncio.TaskGroup() as tg:
        tg.create_task(_play_ping_pong_with_ktp_controller(websock))
        tg.create_task(_send_refresh_exams(websock))


def trigger_graceful_shutdown() -> None:
    os.kill(os.getpid(), signal.SIGTERM)


@APP.post(
    "/mock/shutdown",
    response_model=None,
    status_code=200,
)
async def shutdown(background_tasks: fastapi.BackgroundTasks) -> None:
    background_tasks.add_task(trigger_graceful_shutdown)


def run() -> int:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--port", type=int, default=18001)

    args = parser.parse_args()

    uvicorn.run(
        "ktp_controller.examomatic.mock.main:APP",
        host="127.0.0.1",
        port=args.port,
        reload=False,
        timeout_graceful_shutdown=1,
    )

    return 0
