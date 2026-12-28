import asyncio

import pytest

import ktp_controller.agent.abitti2_recovery_events as recovery_events

_DATA = {"old_version": "v1.0.0", "target_version": "v1.9.0"}


@pytest.fixture
def record_event(mocker):
    return mocker.patch("ktp_controller.api.client.record_event")


def _recorded(record_event):
    return [
        (str(event_type).removeprefix("abitti2_recovery_"), data.get("error"))
        for event_type, data in (call.args for call in record_event.await_args_list)
    ]


@pytest.mark.anyio
async def test_start_and_each_error_are_recorded_once(record_event):
    events = recovery_events.RecoveryEvents()

    for error in ("boom", "boom", "bang"):
        events.started(_DATA)
        events.failed(_DATA, error)
    events.succeeded(_DATA)
    await events.wait_until_idle()

    assert _recorded(record_event) == [
        ("started", None),
        ("failed", "boom"),
        ("failed", "bang"),
        ("succeeded", None),
    ]


@pytest.mark.parametrize("ending", ["end", "succeeded"])
@pytest.mark.anyio
async def test_next_recovery_is_recorded_again(record_event, ending):
    events = recovery_events.RecoveryEvents()
    events.started(_DATA)
    events.failed(_DATA, "boom")
    if ending == "end":
        events.end()
    else:
        events.succeeded(_DATA)

    events.started(_DATA)
    events.failed(_DATA, "boom")
    await events.wait_until_idle()

    assert _recorded(record_event)[-2:] == [("started", None), ("failed", "boom")]


@pytest.mark.anyio
async def test_number_of_failures_is_limited(record_event):
    events = recovery_events.RecoveryEvents()

    for attempt in range(20):
        events.failed(_DATA, f"error {attempt}")
    await events.wait_until_idle()

    assert record_event.await_count == 5


@pytest.mark.anyio
async def test_unsent_events_are_sent_on_flush_in_order(record_event):
    record_event.side_effect = OSError("API is down")
    events = recovery_events.RecoveryEvents()
    events.started(_DATA)
    events.succeeded(_DATA)
    await events.wait_until_idle()

    record_event.reset_mock(side_effect=True)
    events.flush()
    await events.wait_until_idle()

    assert _recorded(record_event) == [("started", None), ("succeeded", None)]


@pytest.mark.anyio
async def test_hanging_api_does_not_block(record_event):
    answer = asyncio.Event()

    async def hang(*args):
        await answer.wait()

    record_event.side_effect = hang
    events = recovery_events.RecoveryEvents()

    # None of these waits for the API.
    events.started(_DATA)
    events.failed(_DATA, "boom")
    events.flush()

    answer.set()
    await events.wait_until_idle()
    assert _recorded(record_event) == [("started", None), ("failed", "boom")]
