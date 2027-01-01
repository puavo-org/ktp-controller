# Standard library imports
import typing
import uuid

# Third-party imports
# Internal imports
import ktp_controller.messages
import ktp_controller.redis
import ktp_controller.schemas

# Relative imports


__all__ = [
    "PUBSUB_CHANNEL",
    "broadcast_abitti2_stats_changed",
    "broadcast_agent_connection",
    "broadcast_status_report",
    "forward_command_message",
    "forward_command_result_message",
]


PUBSUB_CHANNEL = f"ktp-controller__ui_messages__{uuid.uuid4()!s}"


async def forward_command_message(
    command_message: ktp_controller.messages.CommandMessage,
) -> None:
    await ktp_controller.redis.pubsub_send(command_message, PUBSUB_CHANNEL)


async def forward_command_result_message(
    command_result_message: ktp_controller.messages.CommandResultMessage,
) -> None:
    await ktp_controller.redis.pubsub_send(command_result_message, PUBSUB_CHANNEL)


async def broadcast_status_report(status_report_dict: dict[str, typing.Any]) -> None:
    status_report = ktp_controller.schemas.StatusReport.model_validate(
        status_report_dict
    )
    status_report_data = ktp_controller.messages.StatusReportData(
        status_report=status_report
    )
    status_report_message = ktp_controller.messages.StatusReportMessage(
        data=status_report_data
    )

    await ktp_controller.redis.pubsub_send(status_report_message, PUBSUB_CHANNEL)


async def broadcast_abitti2_stats_changed() -> None:
    abitti2_stats_changed_message = ktp_controller.messages.Abitti2StatsChangedMessage()

    await ktp_controller.redis.pubsub_send(
        abitti2_stats_changed_message, PUBSUB_CHANNEL
    )


async def broadcast_agent_connection(
    message: ktp_controller.messages.AgentConnectionMessage,
) -> None:
    await ktp_controller.redis.pubsub_send(message, PUBSUB_CHANNEL)
