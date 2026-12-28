"""Record the progress of an Abitti2 installation recovery as events.

The recovery must not depend on the API, so events are sent in the
background and failures to send them are only logged. Unsent events are
kept in memory and sent again on the next flush().
"""

# Standard library imports
import asyncio
import collections
import logging
import typing

# Internal imports
import ktp_controller.api.client
import ktp_controller.events

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "RecoveryEvents",
]


# The errors may differ on every attempt, this keeps them from
# flooding the event log.
_MAX_FAILURE_EVENTS = 5

_MAX_UNSENT_EVENTS = 100


class RecoveryEvents:
    """The events of the recoveries, one recovery at a time.

    A recovery is attempted repeatedly until it succeeds. Its start is
    recorded once, and each of its errors only once.
    """

    def __init__(self) -> None:
        self.__unsent: collections.deque[
            tuple[ktp_controller.events.EventType, dict[str, typing.Any]]
        ] = collections.deque(maxlen=_MAX_UNSENT_EVENTS)
        self.__sender: asyncio.Task[None] | None = None
        self.__is_started = False
        self.__errors: set[str] = set()

    def started(self, data: dict[str, typing.Any]) -> None:
        if self.__is_started:
            return
        self.__is_started = True
        self.__add(ktp_controller.events.EventType.ABITTI2_RECOVERY_STARTED, data)

    def failed(self, data: dict[str, typing.Any], error: str) -> None:
        if error in self.__errors or len(self.__errors) >= _MAX_FAILURE_EVENTS:
            return
        self.__errors.add(error)
        self.__add(
            ktp_controller.events.EventType.ABITTI2_RECOVERY_FAILED,
            {**data, "error": error},
        )

    def succeeded(self, data: dict[str, typing.Any]) -> None:
        self.__add(ktp_controller.events.EventType.ABITTI2_RECOVERY_SUCCEEDED, data)
        self.end()

    def end(self) -> None:
        """Forget what has been recorded about the current recovery."""
        self.__is_started = False
        self.__errors.clear()

    def flush(self) -> None:
        """Start sending unsent events, without waiting for it."""
        if self.__unsent and (self.__sender is None or self.__sender.done()):
            self.__sender = asyncio.create_task(self.__send())

    async def wait_until_idle(self) -> None:
        """Wait until nothing is being sent."""
        if self.__sender is not None:
            await self.__sender

    def __add(
        self,
        event_type: ktp_controller.events.EventType,
        data: dict[str, typing.Any],
    ) -> None:
        self.__unsent.append((event_type, data))
        self.flush()

    async def __send(self) -> None:
        # One at a time, to keep them in order.
        while self.__unsent:
            event = self.__unsent[0]
            try:
                await ktp_controller.api.client.record_event(*event)
            except Exception as error:
                _LOGGER.warning("Failed to record event %s: %s", event[0], error)
                return
            # Unless it was already pushed out by newer ones.
            if self.__unsent and self.__unsent[0] is event:
                self.__unsent.popleft()
