# Standard library imports
import argparse
import asyncio
import datetime
import json
import re
import sys
import typing
import uuid

# Third-party imports
import yaml

# Internal imports
from ktp_controller import VERSION


async def _command_api_async_command(
    args: argparse.Namespace, ui_websock: typing.Any
) -> str:
    import ktp_controller.api.client

    return await ktp_controller.api.client.async_command(args.COMMAND)


async def _wait_for_fresh_status_report(
    ui_websock: typing.Any, timeout: float
) -> dict[str, typing.Any] | None:
    """Waits for the next status_report message pushed over ui_websock.

    Connecting to ui_websocket already makes the API ask the agent for
    a fresh report (see api/system/routes.py:_handle_websocket), so the
    first status_report message received here reflects current state,
    unlike the cached report get_last_status_report() returns.
    """
    import ktp_controller.messages
    import ktp_controller.utils

    try:
        async with asyncio.timeout(timeout):
            async for data in ui_websock:
                try:
                    message_dict = ktp_controller.utils.json_loads_dict(data)
                except ValueError:
                    continue
                if (
                    message_dict["kind"]
                    != ktp_controller.messages.MessageKind.STATUS_REPORT
                ):
                    continue
                status_report_message = (
                    ktp_controller.messages.StatusReportMessage.model_validate(
                        message_dict
                    )
                )
                status_report_dict = (
                    status_report_message.data.status_report.model_dump(mode="json")
                )
                status_report_dict.setdefault("reported_at", None)
                return status_report_dict
    except TimeoutError:
        pass

    return None


def _print_as_yaml(obj: typing.Any) -> None:
    print(
        yaml.dump(
            obj,
            default_flow_style=False,
            sort_keys=False,
        )
    )


def _agofy(last_status_report: dict[str, typing.Any]) -> None:
    import ktp_controller.utils

    if last_status_report["reported_at"] is not None:
        reported_at_ago = ktp_controller.utils.relatimestr(
            last_status_report["reported_at"]
        )
        last_status_report["reported_at"] += f" ({reported_at_ago})"

    created_at_ago = ktp_controller.utils.relatimestr(last_status_report["created_at"])
    last_status_report["created_at"] += f" ({created_at_ago})"

    ktp_controller_started_at_ago = ktp_controller.utils.relatimestr(
        last_status_report["ktp_controller"]["started_at"]
    )
    last_status_report["ktp_controller"]["started_at"] += (
        f" ({ktp_controller_started_at_ago})"
    )

    ep = last_status_report["ktp_controller"]["current_exam_package"]
    if ep is not None:
        for f in ("state_changed_at", "started_at", "archived_at"):
            if ep[f] is not None:
                ep[f] += f" ({ktp_controller.utils.relatimestr(ep[f])})"

    for ex in last_status_report["abitti2"]["exams"] or []:
        for f in ("started_at",):
            if ex[f] is not None:
                ex[f] += f" ({ktp_controller.utils.relatimestr(ex[f])})"

    if last_status_report["abitti2"]["last_message_received_at"] is not None:
        abitti2_last_message_received_at_ago = ktp_controller.utils.relatimestr(
            last_status_report["abitti2"]["last_message_received_at"]
        )
        last_status_report["abitti2"]["last_message_received_at"] += (
            f" ({abitti2_last_message_received_at_ago})"
        )


async def _command_status(args: argparse.Namespace, ui_websock: typing.Any) -> None:
    import ktp_controller.api.client

    last_status_report = await _wait_for_fresh_status_report(ui_websock, args.timeout)

    if args.format == "json":
        print(json.dumps(last_status_report, indent=2))
        return

    current_exam_package = await ktp_controller.api.client.get_current_exam_package()

    if current_exam_package is None:
        print("# Current exam package: -")
    else:
        print("# Current exam package:")
        scheduled_exam_external_ids = current_exam_package.pop(
            "scheduled_exam_external_ids"
        )
        for scheduled_exam_external_id in scheduled_exam_external_ids:
            scheduled_exam = await ktp_controller.api.client.get_scheduled_exam(
                scheduled_exam_external_id
            )
            current_exam_package.setdefault("scheduled_exams", []).append(
                scheduled_exam
            )
        _print_as_yaml(current_exam_package)
    print()
    if last_status_report is None:
        print("# Last status report: -")
    else:
        print("# Last status report:")

        _agofy(last_status_report)
        if not args.show_cached_files:
            last_status_report["ktp_controller"].pop("cached_files")
        _print_as_yaml(last_status_report)
    print()

    return


async def _command_rescue(args: argparse.Namespace, ui_websock: typing.Any) -> None:
    import ktp_controller.cli.rescue

    await ktp_controller.cli.rescue.run()
    return


async def _command_create_scheduled_task(
    args: argparse.Namespace, ui_websock: typing.Any
) -> None:
    import httpx2

    import ktp_controller.api.client
    import ktp_controller.os
    import ktp_controller.scheduled_tasks

    if args.task_type == "install-abitti2":
        payload = {"type": args.task_type, "version": args.version}
    else:
        payload = {"type": args.task_type, "message": args.message}

    try:
        scheduled_task = await ktp_controller.api.client.create_scheduled_task(
            ktp_controller.scheduled_tasks.ScheduledTaskPayloadAdapter.validate_python(
                payload
            ),
            ktp_controller.scheduled_tasks.ScheduledTaskTriggerAdapter.validate_python(
                {"not_before": args.not_before}
            ),
            created_by=ktp_controller.os.get_login_user(),
        )
    except httpx2.HTTPStatusError as http_status_error:
        if http_status_error.response.status_code != 409:
            raise
        sys.exit(
            f"ERROR: {args.COMMAND} failed: "
            f"{http_status_error.response.json()['detail']}"
        )
    _print_as_yaml(scheduled_task)


async def _command_cancel_scheduled_task(
    args: argparse.Namespace, ui_websock: typing.Any
) -> None:
    import httpx2

    import ktp_controller.api.client

    try:
        scheduled_task = await ktp_controller.api.client.cancel_scheduled_task(
            args.uuid
        )
    except httpx2.HTTPStatusError as http_status_error:
        # Unknown task, or not pending anymore.
        if http_status_error.response.status_code not in (404, 409):
            raise
        sys.exit(
            f"ERROR: {args.COMMAND} failed: "
            f"{http_status_error.response.json()['detail']}"
        )
    _print_as_yaml(scheduled_task)


async def _command_list_scheduled_tasks(
    args: argparse.Namespace, ui_websock: typing.Any
) -> None:
    import ktp_controller.api.client

    _print_as_yaml(
        await ktp_controller.api.client.list_scheduled_tasks(state=args.state)
    )


async def _command_event_log(args: argparse.Namespace, ui_websock: typing.Any) -> None:
    import ktp_controller.api.client

    _print_as_yaml(await ktp_controller.api.client.list_events(limit=args.limit))


def _event_limit(value: str) -> int:
    # The API accepts this range, see
    # ktp_controller.api.event.schemas.ListEventsData.
    if not value.isdecimal() or not 1 <= int(value) <= 1000:
        raise argparse.ArgumentTypeError(f"not a number from 1 to 1000: {value!r}")
    return int(value)


def _abitti2_version(value: str) -> str:
    # Checked here too, to fail without a traceback. See
    # ktp_controller.scheduled_tasks.InstallAbitti2TaskPayload.
    if not re.fullmatch(r"latest|v?\d+\.\d+\.\d+", value):
        raise argparse.ArgumentTypeError(f"not latest or a version: {value!r}")
    return value


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError as value_error:
        raise argparse.ArgumentTypeError(f"not a uuid: {value!r}") from value_error


def _aware_datetime(value: str) -> datetime.datetime:
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError as value_error:
        raise argparse.ArgumentTypeError(str(value_error)) from value_error
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(f"timezone is missing: {value!r}")
    return parsed


_COMMANDS: dict[
    str,
    typing.Callable[[argparse.Namespace, typing.Any], typing.Awaitable[str | None]],
] = {
    "enable_auto_control": _command_api_async_command,
    "disable_auto_control": _command_api_async_command,
    "start_current_exam_package": _command_api_async_command,
    "stop_current_exam_package": _command_api_async_command,
    "archive_current_exam_package": _command_api_async_command,
    "prepare_current_exam_package": _command_api_async_command,
    "crash_agent": _command_api_async_command,
    "status": _command_status,
    "change_student_access_code": _command_api_async_command,
    "rescue": _command_rescue,
    "create_scheduled_task": _command_create_scheduled_task,
    "cancel_scheduled_task": _command_cancel_scheduled_task,
    "list_scheduled_tasks": _command_list_scheduled_tasks,
    "event_log": _command_event_log,
}

_COMMAND_ARGUMENTS: dict[str, list[tuple[tuple[str, ...], dict[str, typing.Any]]]] = {
    "create_scheduled_task": [
        (
            ("task_type",),
            # Literal choices to keep the CLI start-up fast, see
            # ktp_controller.scheduled_tasks.ScheduledTaskType.
            {"help": "type of the task", "choices": ("noop", "install-abitti2")},
        ),
        (
            ("--message",),
            {"help": "message of a noop task", "default": ""},
        ),
        (
            ("--version",),
            {
                "help": (
                    "version to install with install-abitti2, latest or e.g. "
                    "1.42.0. Installing destroys all data of the Abitti2 server, "
                    "including exam answers"
                ),
                "type": _abitti2_version,
            },
        ),
        (
            ("--not-before",),
            {
                "help": (
                    "do not run the task before this ISO 8601 time with a "
                    "timezone, e.g. 2030-01-31T18:00+02:00"
                ),
                "type": _aware_datetime,
            },
        ),
    ],
    "cancel_scheduled_task": [
        (
            ("uuid",),
            {"help": "uuid of a pending task", "type": _uuid},
        ),
    ],
    "list_scheduled_tasks": [
        (
            ("--state",),
            # Literal choices, see ktp_controller.scheduled_tasks.ScheduledTaskState.
            {
                "help": "list only tasks in this state",
                "choices": ("pending", "running", "succeeded", "failed", "cancelled"),
            },
        ),
    ],
    "event_log": [
        (
            ("--limit",),
            {
                "help": "number of events to show, newest first, at most 1000",
                "type": _event_limit,
                "default": 100,
            },
        ),
    ],
    "status": [
        (
            ("--show-cached-files",),
            {"help": "show cached files", "action": "store_true", "default": False},
        ),
        (
            ("--format",),
            {
                "help": "output format",
                "choices": ("pretty", "json"),
                "default": "pretty",
            },
        ),
        (
            ("--timeout",),
            {
                "help": (
                    "seconds to wait for a fresh status report pushed over "
                    "the websocket before giving up"
                ),
                "type": float,
                "default": 30.0,
            },
        ),
    ],
}


async def _dispatch_command(args: argparse.Namespace) -> int:
    # Lazily imported here to avoid long start-up time of this script.
    import httpx2
    import websockets

    import ktp_controller.api.client
    import ktp_controller.messages
    import ktp_controller.utils

    if args.COMMAND == "rescue":
        # rescue stops the API mid-flight itself, so it must never
        # depend on, or risk crashing on close of, a websocket
        # connection to it.
        await _COMMANDS[args.COMMAND](args, None)
        return 0

    command_result_data = None

    ui_websock_url = ktp_controller.api.client.get_ui_websock_url()

    try:
        async with websockets.connect(ui_websock_url) as ui_websock:
            command_uuid: str | None = await _COMMANDS[args.COMMAND](args, ui_websock)
            if command_uuid is not None:
                async for data in ui_websock:
                    try:
                        message_dict = ktp_controller.utils.json_loads_dict(data)
                    except ValueError:
                        # Most probably a programming error, API should not
                        # send invalid JSON to agents.
                        print(
                            f"ERROR: API sent invalid JSON data: {data!r}",
                            file=sys.stderr,
                        )
                        continue
                    if message_dict["kind"] != "command_result":
                        continue
                    command_result_message = (
                        ktp_controller.messages.CommandResultMessage.model_validate(
                            message_dict
                        )
                    )
                    command_result_data = command_result_message.data
                    if str(command_result_data.command_uuid) != command_uuid:
                        continue
                    break
    except httpx2.HTTPStatusError as http_error:
        try:
            detail = http_error.response.json()["detail"]
        except (ValueError, KeyError):
            detail = str(http_error)
        print(f"ERROR: {args.COMMAND} failed: {detail}", file=sys.stderr)
        return 1
    except ConnectionRefusedError:
        print(
            f"ERROR: {args.COMMAND} failed: failed to connect to the API at {ui_websock_url!r}: connection refused",
            file=sys.stderr,
        )
        return 1
    if command_result_data is not None and not command_result_data.command_status.is_ok:
        print(
            f"ERROR: {args.COMMAND} failed: {command_result_data.error_message}",
            file=sys.stderr,
        )
        return 1

    return 0


def run_command(args: argparse.Namespace) -> int:
    return asyncio.run(_dispatch_command(args))


def run() -> int:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("--version", action="version", version=VERSION)
    subparsers = parser.add_subparsers(title="Commands", dest="COMMAND", required=True)
    for command in _COMMANDS:
        subparser = subparsers.add_parser(command)
        for cmd_args, cmd_kwargs in _COMMAND_ARGUMENTS.get(command, []):
            subparser.add_argument(*cmd_args, **cmd_kwargs)

    args = parser.parse_args()

    if getattr(args, "task_type", None) == "install-abitti2" and args.version is None:
        parser.error("install-abitti2 requires --version")

    return run_command(args)
