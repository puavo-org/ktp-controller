import httpx2

import ktp_controller.wui.auth


def test_unauthenticated_htmx_request_redirects_to_hx_current_url(wui_client):
    # The htmx request that tripped the auth check targets its own small
    # endpoint (e.g. a /nav_status background poll), not the page the
    # browser is actually showing. HX-Current-URL carries the browser's
    # real location, so "next" should come from that, not from the
    # request's own path.
    response = wui_client.get(
        "/",
        headers={
            "HX-Request": "true",
            "HX-Current-URL": "https://testserver/invigilator/",
        },
    )

    assert response.status_code == 200
    assert response.headers["HX-Redirect"] == "/login?next=%2Finvigilator%2F"


def test_unauthenticated_htmx_request_without_hx_current_url_falls_back_to_request_path(
    wui_client,
):
    response = wui_client.get("/", headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert response.headers["HX-Redirect"] == "/login?next=%2F"


def test_unauthenticated_non_htmx_request_ignores_hx_current_url(wui_client):
    # Real browser navigations never send HX-Current-URL, but guard
    # against it being misused if some client did send it - "next" must
    # still track the request's own path in that branch.
    response = wui_client.get(
        "/", headers={"HX-Current-URL": "https://testserver/invigilator/"}
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2F"


def test_static_file_served_through_forwarded_prefix(wui_client):
    # Regression test: StaticFiles is mounted (APP.mount), and a Mount
    # accumulates root_path for its child scope rather than stripping its
    # own prefix from scope["path"] - it relies on nginx forwarding the
    # full, un-stripped path (see
    # ktp_controller.networking.nginx.enable_wui_reverse_proxy) so Starlette
    # can recompute the mount-relative path on the fly. Forwarding an
    # already-stripped path here previously made every static asset 404
    # once a prefix was in play.
    response = wui_client.get(
        "/remote/12345/static/pico.min.css",
        headers={"X-Forwarded-Prefix": "/remote/12345"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/css; charset=utf-8"


def _log_in(override_session):
    override_session(
        ktp_controller.wui.auth.Session(
            session_id="test-session",
            username="alice",
            permissions=frozenset({"wui.landing.view"}),
        )
    )


def test_page_tells_that_the_api_does_not_answer(wui_client, override_session, mocker):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        side_effect=httpx2.ConnectError("refused"),
    )
    _log_in(override_session)

    # The override covers only the route: the page's language is
    # negotiated here, as there is no real session.
    response = wui_client.get("/", headers={"accept-language": "en"})

    assert response.status_code == 503
    assert "No connection to the server" in response.text
    assert '<meta http-equiv="refresh"' in response.text


def test_htmx_request_gets_no_page_when_the_api_does_not_answer(
    wui_client, override_session, mocker
):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        side_effect=httpx2.ConnectError("refused"),
    )
    _log_in(override_session)

    response = wui_client.get("/nav_status", headers={"HX-Request": "true"})

    assert response.status_code == 503
    assert response.content == b""
