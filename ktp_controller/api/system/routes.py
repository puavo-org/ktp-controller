# Standard library imports
import asyncio
import collections.abc
import contextlib
import functools
import json
import logging
import typing

# Third-party imports
import fastapi
import fastapi.exceptions
import pydantic
import sqlalchemy
import sqlalchemy.orm
import sqlalchemy.sql

import ktp_controller.agent.utils
import ktp_controller.api.utils
import ktp_controller.events
import ktp_controller.messages
import ktp_controller.pydantic
import ktp_controller.redis
import ktp_controller.ui
from ktp_controller.api import models

# Internal imports
from ktp_controller.api.database import get_db
from ktp_controller.api.event.log import record_event

# Relative imports
from . import schemas

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "router",
]

router = fastapi.APIRouter(tags=["system"])

# Internal signals, not worth logging.
_UNLOGGED_COMMANDS = (ktp_controller.messages.Command.CREATE_STATUS_REPORT,)


async def _keep_silent_websocket_alive(websock: fastapi.WebSocket) -> None:
    while True:
        try:
            data = await asyncio.wait_for(websock.receive_json(), timeout=2)
        except fastapi.WebSocketDisconnect:
            _LOGGER.info("Websocket %r disconnected.", websock.client)
            break
        except TimeoutError:
            continue
        except json.decoder.JSONDecodeError:
            _LOGGER.warning(
                "Got invalid json from silent websocket %r!. Disconnecting.",
                websock.client,
            )
            break
        else:
            _LOGGER.warning(
                "Got %r from silent websocket %r! Disconnecting.", data, websock.client
            )
            break


async def _handle_websocket(
    *asyncfuncs: collections.abc.Callable[
        [fastapi.WebSocket], collections.abc.Coroutine[typing.Any, typing.Any, None]
    ],
    websock: fastapi.WebSocket,
    channel: str,
    registration: contextlib.AbstractAsyncContextManager[None] | None = None,
) -> None:
    """The registration context, if given, is entered for as long as the
    websocket is registered."""
    await websock.accept()
    try:
        await websock.app.state.pubsub_broadcaster.register_websocket(websock, channel)
        await _send_async_command(
            ktp_controller.messages.SimpleCommandData(
                command=ktp_controller.messages.Command.CREATE_STATUS_REPORT
            )
        )
        async with registration or contextlib.nullcontext(), asyncio.TaskGroup() as tg:
            for asyncfunc in asyncfuncs:
                tg.create_task(asyncfunc(websock))

    finally:
        await websock.app.state.pubsub_broadcaster.unregister_websocket(
            websock, channel
        )


def _agent_connection_message(
    app: fastapi.FastAPI,
) -> ktp_controller.messages.AgentConnectionMessage:
    return ktp_controller.messages.AgentConnectionMessage(
        data=ktp_controller.messages.AgentConnectionData(
            is_connected=app.state.agent_websocket_count > 0
        )
    )


@contextlib.asynccontextmanager
async def _counted_as_agent(
    app: fastapi.FastAPI,
) -> collections.abc.AsyncIterator[None]:
    """Counts the Agent websockets, and tells UI listeners when the first
    one connects or the last one disconnects. A count, because the old
    websocket of a restarted Agent might not be closed yet."""
    app.state.agent_websocket_count += 1
    try:
        if app.state.agent_websocket_count == 1:
            await ktp_controller.ui.broadcast_agent_connection(
                _agent_connection_message(app)
            )
        yield
    finally:
        app.state.agent_websocket_count -= 1
        if app.state.agent_websocket_count == 0:
            await ktp_controller.ui.broadcast_agent_connection(
                _agent_connection_message(app)
            )


async def _send_agent_connection(websock: fastapi.WebSocket) -> None:
    await websock.send_json(
        ktp_controller.pydantic.json_serializable(
            _agent_connection_message(websock.app)
        )
    )


def _record_command_sent(
    db: sqlalchemy.orm.Session,
    command_message: ktp_controller.messages.CommandMessage,
) -> None:
    if command_message.data.command in _UNLOGGED_COMMANDS:
        return
    try:
        record_event(
            db,
            ktp_controller.events.EventType.COMMAND_SENT,
            data={
                "command_uuid": str(command_message.uuid),
                **command_message.data.model_dump(mode="json"),
            },
        )
        db.commit()
    except Exception:
        # The log must never stop a command from being sent.
        db.rollback()
        _LOGGER.exception("Failed to log a sent command")


def _record_command_result(
    db: sqlalchemy.orm.Session,
    result: ktp_controller.messages.CommandResultData,
) -> None:
    command_uuid = str(result.command_uuid)
    try:
        sent_event = (
            db.query(models.Event)
            .filter(
                models.Event.type == str(ktp_controller.events.EventType.COMMAND_SENT),
                models.Event.data["command_uuid"].as_string() == command_uuid,
            )
            .first()
        )
        if sent_event is not None:
            record_event(
                db,
                ktp_controller.events.EventType.COMMAND_FINISHED,
                data={
                    "command_uuid": command_uuid,
                    "command": sent_event.data["command"],
                    "command_status": str(result.command_status),
                    "error_message": result.error_message,
                },
            )
        # Also ends the transaction started by the query, which
        # would otherwise linger as long as the websocket does.
        db.commit()
    except Exception:
        db.rollback()
        _LOGGER.exception("Failed to log a command result")


def _record_command_undelivered(
    db: sqlalchemy.orm.Session,
    command_message: ktp_controller.messages.CommandMessage,
) -> None:
    if command_message.data.command in _UNLOGGED_COMMANDS:
        return
    try:
        record_event(
            db,
            ktp_controller.events.EventType.COMMAND_UNDELIVERED,
            data={
                "command_uuid": str(command_message.uuid),
                "command": str(command_message.data.command),
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        _LOGGER.exception("Failed to log an undelivered command")


async def _send_async_command(
    command_data: ktp_controller.messages.CommandData,
    *,
    db: sqlalchemy.orm.Session | None = None,
) -> str | None:
    """Returns the UUID of the command message, or None if it could not
    be delivered to Agent."""
    command_message = ktp_controller.messages.CommandMessage(data=command_data)
    if db is not None:
        # Before sending, so that the result cannot be logged first.
        _record_command_sent(db, command_message)
    if not await ktp_controller.agent.utils.send_command_message(command_message):
        if db is not None:
            _record_command_undelivered(db, command_message)
        return None
    await ktp_controller.ui.forward_command_message(command_message)
    return str(command_message.uuid)


@router.post(
    "/async_command",
    response_model=pydantic.UUID4,
    status_code=202,
    summary="""\
Asynchronously execute command.
Command will be executed soon after the response is sent.
Return asynchronous message UUID as application/json body.
""",
)
async def _async_command(
    command_data: ktp_controller.messages.CommandData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> str:
    command_uuid = await _send_async_command(command_data, db=db)
    if command_uuid is None:
        raise fastapi.exceptions.HTTPException(503, detail="Agent is not connected")
    return command_uuid


@router.websocket("/ui_websocket")
async def _ui_websocket(websock: fastapi.WebSocket) -> None:
    await _handle_websocket(
        _send_agent_connection,
        _keep_silent_websocket_alive,
        websock=websock,
        channel=ktp_controller.ui.PUBSUB_CHANNEL,
    )


# How many status reports will ever get stored at most. If this limit
# is hit, then latest _get_status_report_preserve_count() will be
# preserved and all the rest deleted.
# approx. 60 / 5 * 60 * 24 * 2
# which means 2 days of reports will be stored, Abitti2 sends one report every 5secs
# This constant is implemented as a function so that it can be easily mocked in tests.
def _get_status_report_max_count() -> int:
    return 35000


def _get_status_report_preserve_count() -> int:
    # 360 difference, means that delete will hit twice per hour
    # because Abitti2 sends status reports one per 5sec.
    return _get_status_report_max_count() - 360  # 60 / 5 * 30 = 360


# Logical invariant
assert 0 < _get_status_report_preserve_count() < _get_status_report_max_count()


@router.post(
    "/save_status_report",
    response_model=None,
    summary="Save status report",
)
async def _save_status_report(
    request: schemas.StatusReport,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    status_report_count = db.query(models.StatusReport).count()
    do_vacuum = False
    if status_report_count >= _get_status_report_max_count():
        delete_subquery = (
            db.query(models.StatusReport.dbid)
            .order_by(models.StatusReport.dbrow_created_at.asc())
            .limit(status_report_count - _get_status_report_preserve_count())
            .subquery()
        )
        db.query(models.StatusReport).filter(
            models.StatusReport.dbid.in_(sqlalchemy.sql.select(delete_subquery))
        ).delete(synchronize_session="fetch")

        do_vacuum = True

    internal_status_report_dict = json.loads(request.model_dump_json())

    db_status_report = models.StatusReport(
        dbid=None, raw_data=internal_status_report_dict
    )
    db.add(db_status_report)
    db.commit()

    if do_vacuum:
        ktp_controller.api.utils.nofail_vacuum(db)

    status_report_dict = internal_status_report_dict.copy()
    status_report_dict.pop("reported_at")

    await ktp_controller.ui.broadcast_status_report(status_report_dict)


@router.post(
    "/get_last_status_report",
    response_model=schemas.StatusReport | None,
    summary="Get last status report",
)
async def _get_last_status_report(
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> schemas.StatusReport | None:
    db_status_report = (
        db.query(models.StatusReport)
        .order_by(models.StatusReport.dbrow_created_at.desc())
        .limit(1)
        .one_or_none()
    )

    if db_status_report is None:
        return None

    try:
        return schemas.StatusReport.model_validate(db_status_report.raw_data)
    except pydantic.ValidationError:
        # StatusReport table contains temporary volatile data, doing
        # data migrations is not worth it. Hence, we might have
        # "invalid" old data there if the system just restarted after
        # an upgrade. If the latest data is invalid, caller just needs
        # to be more patient, wait couple of seconds, and we should
        # have a fresh valid status report available.
        return None


async def _communicate_with_agent(
    websock: fastapi.WebSocket, *, db: sqlalchemy.orm.Session
) -> None:
    async for message in websock.iter_json():
        if message["kind"] == ktp_controller.messages.MessageKind.PING:
            ping_message = ktp_controller.messages.PingMessage.model_validate(message)
            pong_message = ktp_controller.messages.PongMessage(
                data=ktp_controller.messages.PongData(ping_uuid=ping_message.uuid)
            )
            await websock.send_json(
                ktp_controller.pydantic.json_serializable(pong_message)
            )
            continue
        if message["kind"] == ktp_controller.messages.MessageKind.COMMAND_RESULT:
            command_result_message = (
                ktp_controller.messages.CommandResultMessage.model_validate(message)
            )
            if not command_result_message.data.command_status.is_ok:
                _LOGGER.error(
                    "Agent command %r failed", command_result_message.data.command_uuid
                )
            _record_command_result(db, command_result_message.data)
            await ktp_controller.ui.forward_command_result_message(
                command_result_message
            )
            _LOGGER.info("forwarded command result successfully")
            continue
        _LOGGER.warning("Received and ignored unknown message: %s", message)


@router.websocket("/agent_websocket")
async def _agent_websocket(
    websock: fastapi.WebSocket,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    await _handle_websocket(
        functools.partial(_communicate_with_agent, db=db),
        websock=websock,
        channel=ktp_controller.agent.utils.PUBSUB_CHANNEL,
        registration=_counted_as_agent(websock.app),
    )


@router.get(
    "/echo",
    response_model=schemas.Echo,
    summary="Get echo response",
)
async def _get_echo(request: fastapi.Request) -> dict[str, typing.Any]:
    now = ktp_controller.utils.now()

    headers = dict(request.headers)

    return {
        "request": {
            "method": "GET",
            "received_at": now.isoformat(),
            "headers": headers,
        },
    }


@router.post(
    "/save_raw_abitti2_stats_message",
    response_model=None,
    summary="Save raw Abitti2 stats message",
)
async def _save_raw_abitti2_stats_message(
    message: dict[str, typing.Any],
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> None:
    try:
        last_message = await ktp_controller.redis.RAW_ABITTI2_STATS_MESSAGES.lindex(0)
    except IndexError:
        last_message = None
    await ktp_controller.redis.RAW_ABITTI2_STATS_MESSAGES.lpush(message)
    if last_message != message:
        await ktp_controller.ui.broadcast_abitti2_stats_changed()


@router.post(
    "/get_raw_abitti2_stats_messages",
    response_model=list[dict[str, typing.Any]],
    summary="Get raw Abitti2 stats messages",
)
async def _get_raw_abitti2_stats_messages(
    message: dict[str, typing.Any],
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[dict[str, typing.Any]]:
    return await ktp_controller.redis.RAW_ABITTI2_STATS_MESSAGES.getall()
