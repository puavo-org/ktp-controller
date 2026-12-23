# Standard library imports
import json
import logging
import typing

# Internal imports
import ktp_controller.abitti2.utils
import ktp_controller.api.exam.schemas
import ktp_controller.api.scheduled_task.schemas
import ktp_controller.api.system.schemas
import ktp_controller.api.user.schemas
import ktp_controller.httpx2
import ktp_controller.messages
import ktp_controller.scheduled_tasks
import ktp_controller.schemas
import ktp_controller.utils
from ktp_controller import SETTINGS

__all__ = [
    # Utils:
    "eom_exam_info_to_api_exam_info",
    "get_agent_websock_url",
    "get_ui_websock_url",
    # API commands:
    "async_command",
    "cancel_scheduled_task",
    "create_scheduled_task",
    "delete_old_events",
    "delete_old_exam_info",
    "get_current_exam_package",
    "get_due_scheduled_tasks",
    "get_locked_exam_packages",
    "list_events",
    "list_scheduled_tasks",
    "mark_scheduled_task_finished",
    "mark_scheduled_task_running",
    "requeue_stale_scheduled_tasks",
    "set_current_exam_package_state",
    "get_role_permissions",
    "get_scheduled_exam",
    "get_scheduled_exam_package",
    "save_exam_info",
    "save_status_report",
]


_LOGGER = logging.getLogger(__name__)


async def _post(path: str, **kwargs: typing.Any) -> typing.Any:
    kwargs.setdefault("json", {})

    url = ktp_controller.utils.get_url(
        f"{SETTINGS.api_host}:{SETTINGS.api_port}", path, scheme="http"
    )

    response = await ktp_controller.httpx2.post(url, **kwargs)
    return response.json()


def eom_exam_info_to_api_exam_info(
    eom_exam_info: dict[str, typing.Any],
) -> dict[str, typing.Any]:
    scheduled_exams = [
        {
            "external_id": schedule["id"],
            "modified_at": schedule["schedule_modified_at"],
            "exam_title": schedule["exam_title"],
            "start_time": schedule["start_time"],
            "end_time": schedule["end_time"],
            "exam_file_info": {
                "external_id": schedule["file_uuid"],
                "name": schedule["file_name"],
                "sha256": schedule["file_sha256"],
                "size": schedule["file_size"],
                "decrypt_code": schedule["decrypt_code"],
                "modified_at": schedule["exam_modified_at"],
            },
        }
        for schedule in eom_exam_info["schedules"]
    ]

    scheduled_exam_packages = []
    for external_id, package in eom_exam_info["packages"].items():
        scheduled_exam_packages.append(
            {
                "external_id": external_id,
                "start_time": package["start_time"],
                "end_time": package["end_time"],
                "lock_time": package["lock_time"],
                "locked": package["locked"],
                "scheduled_exam_external_ids": package["schedules"],
                "state": None,
                "state_changed_at": None,
                "started_at": None,
                "archived_at": None,
            }
        )
    return ktp_controller.api.exam.schemas.ExamInfo(
        request_id=eom_exam_info["request_id"],
        # pydantic coerces these list-of-dicts into the nested models.
        scheduled_exams=scheduled_exams,  # type: ignore[arg-type]
        scheduled_exam_packages=scheduled_exam_packages,  # type: ignore[arg-type]
        raw_data=eom_exam_info,
    ).model_dump()


def get_agent_websock_url() -> str:
    return ktp_controller.utils.get_url(
        f"{SETTINGS.api_host}:{SETTINGS.api_port}",
        "/api/v1/system/agent_websocket",
        scheme="ws",
    )


def get_ui_websock_url() -> str:
    return ktp_controller.utils.get_url(
        f"{SETTINGS.api_host}:{SETTINGS.api_port}",
        "/api/v1/system/ui_websocket",
        scheme="ws",
    )


# API commands:


async def get_raw_abitti2_stats_messages(
    **kwargs: typing.Any,
) -> list[dict[str, typing.Any]]:
    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/system/get_raw_abitti2_stats_messages", **kwargs),
    )


async def save_raw_abitti2_stats_message(
    message: dict[str, typing.Any], **kwargs: typing.Any
) -> typing.Any:
    kwargs["content"] = json.dumps(message, ensure_ascii=True).encode("ascii")
    kwargs["headers"] = {"Content-Type": "application/json"}

    return await _post("/api/v1/system/save_raw_abitti2_stats_message", **kwargs)


async def save_status_report(
    status_report: dict[str, typing.Any], **kwargs: typing.Any
) -> typing.Any:
    kwargs["content"] = (
        ktp_controller.api.system.schemas.StatusReport.model_validate(status_report)
        .model_dump_json(ensure_ascii=True)
        .encode("ascii")
    )
    kwargs["headers"] = {"Content-Type": "application/json"}

    return await _post("/api/v1/system/save_status_report", **kwargs)


async def get_last_status_report(
    **kwargs: typing.Any,
) -> dict[str, typing.Any] | None:
    return typing.cast(
        "dict[str, typing.Any] | None",
        await _post("/api/v1/system/get_last_status_report", **kwargs),
    )


async def get_student_access_code_and_server_name() -> (
    ktp_controller.schemas.StudentAccessCodeAndServerName | None
):
    last_status_report = await get_last_status_report()
    if last_status_report is None:
        return None

    try:
        student_access_code = last_status_report["abitti2"]["student_access_code"]
    except KeyError:
        # Old reports insert to DB before this commit do not have
        # student_access_code, and it's fine. It's so volatile data
        # afterall that we didn't write data migration for it.
        return None

    domain = last_status_report["abitti2"]["domain"]

    if student_access_code is None or domain is None:
        return None

    try:
        server_name = ktp_controller.abitti2.utils.parse_server_name(domain)
    except ValueError as value_error:
        _LOGGER.error("Unexpected Abitti2 domain %r: %s", domain, value_error)
        return None

    return ktp_controller.schemas.StudentAccessCodeAndServerName.model_validate(
        {
            "student_access_code": student_access_code,
            "server_name": server_name,
        }
    )


async def get_student_access_code() -> ktp_controller.schemas.StudentAccessCode | None:
    student_access_code_and_server_name = (
        await get_student_access_code_and_server_name()
    )
    if student_access_code_and_server_name is None:
        return None

    return student_access_code_and_server_name.student_access_code


async def get_locked_exam_packages(
    **kwargs: typing.Any,
) -> list[dict[str, typing.Any]]:
    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/exam/get_locked_exam_packages", **kwargs),
    )


async def get_upcoming_exam_packages(
    **kwargs: typing.Any,
) -> list[dict[str, typing.Any]]:
    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/exam/get_upcoming_exam_packages", **kwargs),
    )


async def get_current_exams(**kwargs: typing.Any) -> list[dict[str, typing.Any]]:
    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/exam/get_current_exams", **kwargs),
    )


async def get_current_exam_package(**kwargs: typing.Any) -> dict[str, typing.Any]:
    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/exam/get_current_exam_package", **kwargs),
    )


async def set_current_exam_package_state(
    external_id: str, state: str, **kwargs: typing.Any
) -> str:
    kwargs["json"] = {"external_id": external_id, "state": state}

    return typing.cast(
        str, await _post("/api/v1/exam/set_current_exam_package_state", **kwargs)
    )


async def get_scheduled_exam(
    external_id: str, **kwargs: typing.Any
) -> dict[str, typing.Any]:
    kwargs["json"] = {"external_id": external_id}

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/exam/get_scheduled_exam", **kwargs),
    )


async def save_exam_info(
    eom_exam_info: dict[str, typing.Any], **kwargs: typing.Any
) -> typing.Any:
    kwargs["json"] = eom_exam_info_to_api_exam_info(eom_exam_info)

    return await _post("/api/v1/exam/save_exam_info", **kwargs)


async def async_command(
    command: ktp_controller.messages.Command,
    *,
    session_uuid: str | None = None,
    student_uuid: str | None = None,
    allow: bool | None = None,
    created_by: str | None = None,
    **kwargs: typing.Any,
) -> str:
    json_body: dict[str, typing.Any] = {"command": command}
    if session_uuid is not None:
        json_body["session_uuid"] = session_uuid
    if student_uuid is not None:
        json_body["student_uuid"] = student_uuid
    if allow is not None:
        json_body["allow"] = allow
    kwargs["json"] = json_body
    if created_by is not None:
        kwargs["params"] = {"created_by": created_by}

    return typing.cast(str, await _post("/api/v1/system/async_command", **kwargs))


async def get_scheduled_exam_package(
    external_id: str, **kwargs: typing.Any
) -> dict[str, typing.Any]:
    kwargs["json"] = {"external_id": external_id}

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/exam/get_scheduled_exam_package", **kwargs),
    )


async def get_role_permissions(
    role: ktp_controller.schemas.UserRole, **kwargs: typing.Any
) -> list[str]:
    kwargs["json"] = ktp_controller.api.user.schemas.GetRolePermissionsData(
        role=role
    ).model_dump()

    return typing.cast(
        "list[str]",
        await _post("/api/v1/user/get_role_permissions", **kwargs),
    )


async def delete_old_exam_info(*, older_than_days: int, **kwargs: typing.Any) -> None:
    kwargs["json"] = {"older_than_days": older_than_days}

    return typing.cast(
        "None",
        await _post("/api/v1/exam/delete_old_exam_info", **kwargs),
    )


async def list_events(
    *, limit: int = 100, **kwargs: typing.Any
) -> list[dict[str, typing.Any]]:
    kwargs["json"] = {"limit": limit}

    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/event/list_events", **kwargs),
    )


async def delete_old_events(*, older_than_days: int, **kwargs: typing.Any) -> None:
    kwargs["json"] = {"older_than_days": older_than_days}

    await _post("/api/v1/event/delete_old_events", **kwargs)


async def create_scheduled_task(
    payload: ktp_controller.scheduled_tasks.ScheduledTaskPayload,
    trigger: ktp_controller.scheduled_tasks.ScheduledTaskTrigger,
    *,
    created_by: str | None = None,
    **kwargs: typing.Any,
) -> dict[str, typing.Any]:
    kwargs["json"] = ktp_controller.api.scheduled_task.schemas.CreateScheduledTaskData(
        payload=payload, trigger=trigger, created_by=created_by
    ).model_dump()

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/scheduled_task/create_task", **kwargs),
    )


async def list_scheduled_tasks(
    *,
    state: ktp_controller.scheduled_tasks.ScheduledTaskState | None = None,
    **kwargs: typing.Any,
) -> list[dict[str, typing.Any]]:
    kwargs["json"] = {"state": state}

    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/scheduled_task/list_tasks", **kwargs),
    )


async def get_due_scheduled_tasks(
    *, is_idle: bool, **kwargs: typing.Any
) -> list[dict[str, typing.Any]]:
    kwargs["json"] = {"is_idle": is_idle}

    return typing.cast(
        "list[dict[str, typing.Any]]",
        await _post("/api/v1/scheduled_task/get_due_tasks", **kwargs),
    )


async def mark_scheduled_task_running(
    task_uuid: str, **kwargs: typing.Any
) -> dict[str, typing.Any]:
    kwargs["json"] = {"uuid": task_uuid}

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/scheduled_task/mark_task_running", **kwargs),
    )


async def mark_scheduled_task_finished(
    task_uuid: str,
    state: ktp_controller.scheduled_tasks.ScheduledTaskState,
    *,
    last_error: str | None = None,
    **kwargs: typing.Any,
) -> dict[str, typing.Any]:
    kwargs["json"] = {"uuid": task_uuid, "state": state, "last_error": last_error}

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/scheduled_task/mark_task_finished", **kwargs),
    )


async def cancel_scheduled_task(
    task_uuid: str, **kwargs: typing.Any
) -> dict[str, typing.Any]:
    kwargs["json"] = {"uuid": task_uuid}

    return typing.cast(
        "dict[str, typing.Any]",
        await _post("/api/v1/scheduled_task/cancel_task", **kwargs),
    )


async def requeue_stale_scheduled_tasks(**kwargs: typing.Any) -> int:
    return typing.cast(
        int,
        await _post("/api/v1/scheduled_task/requeue_stale_running_tasks", **kwargs),
    )
