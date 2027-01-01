# Standard library imports
import enum
import typing
import uuid

# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic
import ktp_controller.schemas

# Relative imports


__all__ = [
    # Enums:
    "Command",
    "CommandStatus",
    "MessageKind",
    # Types:
    "CommandData",
    "CommandDataAdapter",
    "SimpleCommandData",
    "SetExamSessionPermissionToUseBrowsersCommandData",
    "AllowAudioReplayCommandData",
    "EndStudentExamCommandData",
    "CommandResultData",
    "PongData",
    "StatusReportData",
    "AgentConnectionData",
    "Data",
    "Abitti2StatsChangedMessage",
    "CommandMessage",
    "CommandResultMessage",
    "PingMessage",
    "PongMessage",
    "StatusReportMessage",
    "AgentConnectionMessage",
    "Message",
]


# Enums:


class Command(enum.StrEnum):
    ENABLE_AUTO_CONTROL = "enable_auto_control"
    DISABLE_AUTO_CONTROL = "disable_auto_control"
    STOP_CURRENT_EXAM_PACKAGE = "stop_current_exam_package"
    START_CURRENT_EXAM_PACKAGE = "start_current_exam_package"
    ARCHIVE_CURRENT_EXAM_PACKAGE = "archive_current_exam_package"
    PREPARE_CURRENT_EXAM_PACKAGE = "prepare_current_exam_package"
    CRASH_AGENT = "crash_agent"
    CREATE_STATUS_REPORT = "create_status_report"
    CHANGE_STUDENT_ACCESS_CODE = "change_student_access_code"
    SET_EXAM_SESSION_PERMISSION_TO_USE_BROWSERS = (
        "set_exam_session_permission_to_use_browsers"
    )
    ALLOW_AUDIO_REPLAY = "allow_audio_replay"
    END_STUDENT_EXAM = "end_student_exam"
    REFRESH_EXAM_INFO = "refresh_exam_info"

    def __str__(self) -> str:
        return self.value


class CommandStatus(enum.StrEnum):
    OK = "ok"
    OK_NO_CHANGE = "ok_no_change"
    ERROR = "error"

    def __str__(self) -> str:
        return self.value

    @property
    def is_ok(self) -> bool:
        return self.value == "ok" or self.value.startswith("ok_")


class MessageKind(enum.StrEnum):
    PING = "ping"
    PONG = "pong"
    COMMAND = "command"
    COMMAND_RESULT = "command_result"
    STATUS_REPORT = "status_report"
    ABITTI2_STATS_CHANGED = "abitti2_stats_changed"
    AGENT_CONNECTION = "agent_connection"

    def __str__(self) -> str:
        return self.value


# Types:


class SimpleCommandData(ktp_controller.pydantic.BaseModel):
    """CommandData for every command that takes no parameters."""

    command: typing.Literal[
        Command.ENABLE_AUTO_CONTROL,
        Command.DISABLE_AUTO_CONTROL,
        Command.STOP_CURRENT_EXAM_PACKAGE,
        Command.START_CURRENT_EXAM_PACKAGE,
        Command.ARCHIVE_CURRENT_EXAM_PACKAGE,
        Command.PREPARE_CURRENT_EXAM_PACKAGE,
        Command.CRASH_AGENT,
        Command.CREATE_STATUS_REPORT,
        Command.CHANGE_STUDENT_ACCESS_CODE,
        Command.REFRESH_EXAM_INFO,
    ]


class SetExamSessionPermissionToUseBrowsersCommandData(
    ktp_controller.pydantic.BaseModel
):
    command: typing.Literal[Command.SET_EXAM_SESSION_PERMISSION_TO_USE_BROWSERS] = (
        Command.SET_EXAM_SESSION_PERMISSION_TO_USE_BROWSERS
    )
    session_uuid: str
    student_uuid: str
    allow: bool


class AllowAudioReplayCommandData(ktp_controller.pydantic.BaseModel):
    command: typing.Literal[Command.ALLOW_AUDIO_REPLAY] = Command.ALLOW_AUDIO_REPLAY
    student_uuid: str


class EndStudentExamCommandData(ktp_controller.pydantic.BaseModel):
    command: typing.Literal[Command.END_STUDENT_EXAM] = Command.END_STUDENT_EXAM
    session_uuid: str
    student_uuid: str


CommandData = typing.Annotated[
    SimpleCommandData
    | SetExamSessionPermissionToUseBrowsersCommandData
    | AllowAudioReplayCommandData
    | EndStudentExamCommandData,
    pydantic.Field(discriminator="command"),
]
CommandDataAdapter: pydantic.TypeAdapter[typing.Any] = pydantic.TypeAdapter(CommandData)


class CommandResultData(ktp_controller.pydantic.BaseModel):
    command_uuid: pydantic.UUID4
    command_status: CommandStatus
    error_message: str | None = None


class PongData(ktp_controller.pydantic.BaseModel):
    ping_uuid: pydantic.UUID4


class StatusReportData(ktp_controller.pydantic.BaseModel):
    status_report: ktp_controller.schemas.StatusReport


class AgentConnectionData(ktp_controller.pydantic.BaseModel):
    is_connected: bool


Data = (
    CommandData
    | CommandResultData
    | PongData
    | StatusReportData
    | AgentConnectionData
    | None
)


class _MessageBase(ktp_controller.pydantic.BaseModel):
    uuid: pydantic.UUID4 = pydantic.Field(default_factory=uuid.uuid4)
    kind: MessageKind
    data: Data


class CommandMessage(_MessageBase):
    kind: typing.Literal[MessageKind.COMMAND] = MessageKind.COMMAND
    data: CommandData


class CommandResultMessage(_MessageBase):
    kind: typing.Literal[MessageKind.COMMAND_RESULT] = MessageKind.COMMAND_RESULT
    data: CommandResultData


class PingMessage(_MessageBase):
    kind: typing.Literal[MessageKind.PING] = MessageKind.PING
    data: None = None


class PongMessage(_MessageBase):
    kind: typing.Literal[MessageKind.PONG] = MessageKind.PONG
    data: PongData


class StatusReportMessage(_MessageBase):
    kind: typing.Literal[MessageKind.STATUS_REPORT] = MessageKind.STATUS_REPORT
    data: StatusReportData


class Abitti2StatsChangedMessage(_MessageBase):
    kind: typing.Literal[MessageKind.ABITTI2_STATS_CHANGED] = (
        MessageKind.ABITTI2_STATS_CHANGED
    )
    data: None = None


class AgentConnectionMessage(_MessageBase):
    """Tells UI listeners whether Agent is connected to the API."""

    kind: typing.Literal[MessageKind.AGENT_CONNECTION] = MessageKind.AGENT_CONNECTION
    data: AgentConnectionData


Message = (
    CommandMessage
    | CommandResultMessage
    | PingMessage
    | PongMessage
    | StatusReportMessage
    | Abitti2StatsChangedMessage
    | AgentConnectionMessage
)
