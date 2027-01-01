import asyncio
import datetime

import pytest
import starlette.testclient

import ktp_controller.utils
import ktp_controller.wui.auth
import ktp_controller.wui.main
import ktp_controller.wui.utils
from tests.html_helpers import _nav_item_tag, _tag_by_id
from tests.test_wui_landing_route import _exam_package, _next_exam_package


@pytest.fixture(autouse=True)
def _mock_last_status_report(mocker):
    mocker.patch("ktp_controller.api.client.get_last_status_report", return_value=None)


def test_ws_rejects_without_session(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        side_effect=ktp_controller.wui.auth.NotAuthenticatedError,
    )

    with pytest.raises(starlette.testclient.WebSocketDisconnect) as exc_info:
        with wui_client.websocket_connect("/ws"):
            pass

    assert exc_info.value.code == 4401


def test_ws_rejects_without_permission(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset(),
        ),
    )

    with pytest.raises(starlette.testclient.WebSocketDisconnect) as exc_info:
        with wui_client.websocket_connect("/ws"):
            pass

    assert exc_info.value.code == 4403


def test_ws_registers_and_unregisters(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.invigilator.view"}),
        ),
    )
    register_mock = mocker.patch.object(
        ktp_controller.wui.main.APP.state.live_update_registry,
        "register",
        new=mocker.AsyncMock(),
    )
    unregister_mock = mocker.patch.object(
        ktp_controller.wui.main.APP.state.live_update_registry,
        "unregister",
        new=mocker.AsyncMock(),
    )

    with wui_client.websocket_connect("/ws", headers={"origin": "http://testserver"}):
        pass

    register_mock.assert_awaited_once()
    unregister_mock.assert_awaited_once()


def test_ws_tells_server_state_to_a_new_browser(wui_client, mocker, monkeypatch):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.invigilator.view"}),
        ),
    )
    registry = ktp_controller.wui.utils.BrowserSocketRegistry()
    # Not patch.object: State would lose the attribute on restore.
    mocker.patch.dict(
        ktp_controller.wui.main.APP.state._state, {"live_update_registry": registry}
    )
    asyncio.run(registry.set_server_reachable(False))

    with wui_client.websocket_connect(
        "/ws", headers={"origin": "http://testserver"}
    ) as websock:
        assert websock.receive_text() == "server_unreachable"


def test_ws_accepts_with_only_landing_permission(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
        ),
    )
    register_mock = mocker.patch.object(
        ktp_controller.wui.main.APP.state.live_update_registry,
        "register",
        new=mocker.AsyncMock(),
    )
    unregister_mock = mocker.patch.object(
        ktp_controller.wui.main.APP.state.live_update_registry,
        "unregister",
        new=mocker.AsyncMock(),
    )

    with wui_client.websocket_connect("/ws", headers={"origin": "http://testserver"}):
        pass

    register_mock.assert_awaited_once()
    unregister_mock.assert_awaited_once()


def test_ws_rejects_with_mismatched_origin(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.invigilator.view"}),
        ),
    )

    with pytest.raises(starlette.testclient.WebSocketDisconnect) as exc_info:
        with wui_client.websocket_connect(
            "/ws", headers={"origin": "https://attacker.example"}
        ):
            pass

    assert exc_info.value.code == 4403


def test_ws_rejects_without_origin_or_referer(wui_client, mocker):
    mocker.patch(
        "ktp_controller.wui.auth.get_current_session",
        return_value=ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.invigilator.view"}),
        ),
    )

    with pytest.raises(starlette.testclient.WebSocketDisconnect) as exc_info:
        with wui_client.websocket_connect("/ws"):
            pass

    assert exc_info.value.code == 4403


def test_nav_status_requires_login(wui_client):
    response = wui_client.get("/nav_status")

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_nav_status_forbidden_without_either_view_permission(
    wui_client, override_session
):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset(),
        )
    )

    response = wui_client.get("/nav_status")

    assert response.status_code == 403


@pytest.mark.parametrize("permission", ["wui.invigilator.view", "wui.landing.view"])
def test_nav_status_allowed_with_either_view_permission(
    wui_client, override_session, permission
):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({permission}),
            locale="en",
        )
    )

    response = wui_client.get("/nav_status")

    assert response.status_code == 200
    nav_item = _nav_item_tag(response.text, "Exam server")
    assert "value-warning" not in nav_item
    assert "severity-icon" not in nav_item


def test_nav_status_shows_warning_for_soon_expiring_cert(
    wui_client, override_session, mocker, make_status_report
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(
            abitti2_cert_expires_at=(
                datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=1)
            ).isoformat()
        ),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/nav_status")

    assert response.status_code == 200
    nav_item = _nav_item_tag(response.text, "Exam server")
    assert "value-warning" in nav_item
    assert "severity-icon" in nav_item


def test_nav_status_marks_current_when_on_landing_page(wui_client, override_session):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get(
        "/nav_status", headers={"HX-Current-URL": "http://testserver/"}
    )

    assert response.status_code == 200
    nav_item = _nav_item_tag(response.text, "Exam server")
    assert 'aria-current="page"' in nav_item


def test_nav_status_not_current_when_on_another_page(wui_client, override_session):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get(
        "/nav_status",
        headers={"HX-Current-URL": "http://testserver/invigilator/"},
    )

    assert response.status_code == 200
    nav_item = _nav_item_tag(response.text, "Exam server")
    assert "aria-current" not in nav_item


def test_footer_exam_times_requires_login(wui_client):
    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_footer_exam_times_forbidden_without_either_view_permission(
    wui_client, override_session
):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset(),
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 403


@pytest.mark.parametrize("permission", ["wui.invigilator.view", "wui.landing.view"])
def test_footer_exam_times_allowed_with_either_view_permission(
    wui_client, override_session, permission
):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({permission}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    assert "<html" not in response.text
    assert 'id="footer-exam-times"' in response.text


def test_footer_exam_times_shows_dash_without_current_or_next_package(
    wui_client, override_session, mocker, make_status_report
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    assert 'id="footer-current-exam-ends"' not in response.text
    assert 'id="footer-next-exam-starts"' not in response.text
    assert "Current exam ends: -" in response.text
    assert "Next exam starts: -" in response.text


def test_footer_exam_times_shows_current_package_end_time(
    wui_client, override_session, mocker, make_status_report
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(current_exam_package=_exam_package()),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    assert 'id="footer-current-exam-ends"' in response.text
    assert 'data-scheduled-end="' in response.text


def test_footer_exam_times_shows_next_package_start_time_when_present(
    wui_client, override_session, mocker, make_status_report
):
    # The current package has already started, so without the next
    # package present, "Next exam starts" would otherwise fall back to
    # nothing (see test_footer_exam_times_shows_dash_for_already_running_...).
    next_package = _next_exam_package()
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(
            next_exam_packages=[next_package], current_exam_package=_exam_package()
        ),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    next_starts = _tag_by_id(response.text, "span", "footer-next-exam-starts")
    assert next_package["scheduled_start_time"][:16] in next_starts


def test_footer_exam_times_falls_back_to_current_package_start_time(
    wui_client, override_session, mocker, make_status_report
):
    now = ktp_controller.utils.utcnow()
    not_yet_started_start_time = (now + datetime.timedelta(minutes=10)).isoformat()
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(
            current_exam_package=_exam_package(
                state="ready",
                scheduled_start_time=not_yet_started_start_time,
                started_at=None,
            )
        ),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    next_starts = _tag_by_id(response.text, "span", "footer-next-exam-starts")
    assert not_yet_started_start_time[:16] in next_starts


def test_footer_exam_times_shows_dash_for_already_running_current_package_without_next(
    wui_client, override_session, mocker, make_status_report
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(current_exam_package=_exam_package()),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    assert 'id="footer-next-exam-starts"' not in response.text


def test_footer_exam_times_self_refreshes(
    wui_client, override_session, mocker, make_status_report
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=make_status_report(),
    )
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
            locale="en",
        )
    )

    response = wui_client.get("/footer_exam_times")

    assert response.status_code == 200
    assert 'hx-get="/footer_exam_times"' in response.text
    assert 'hx-trigger="live-update from:body throttle:2s"' in response.text
    assert 'hx-target="this"' in response.text
    assert 'hx-swap="outerHTML"' in response.text
