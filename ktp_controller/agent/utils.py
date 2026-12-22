# Standard library imports
import logging
import uuid

# Third-party imports
# Internal imports
import ktp_controller.messages
import ktp_controller.redis

# Relative imports

__all__ = [
    "PUBSUB_CHANNEL",
    "send_command_message",
]


_LOGGER = logging.getLogger(__name__)

PUBSUB_CHANNEL = f"ktp-controller__agent_messages__{uuid.uuid4()!s}"


async def send_command_message(
    command_message: ktp_controller.messages.CommandMessage,
) -> bool:
    """Returns False if there is no Agent connected to receive the command.

    API subscribes to the channel only while an Agent websocket is
    registered."""
    return await ktp_controller.redis.pubsub_send(command_message, PUBSUB_CHANNEL) > 0
