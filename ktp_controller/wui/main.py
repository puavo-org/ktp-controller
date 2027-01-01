# Standard library imports
import asyncio
import collections.abc
import contextlib
import logging
import logging.config
import os.path
import urllib.parse

# Third-party imports
import fastapi
import fastapi.responses
import fastapi.staticfiles
import fastapi.templating
import httpx2
import uvicorn

# Internal imports
import ktp_controller.networking
import ktp_controller.os
import ktp_controller.wui.actions.routes
import ktp_controller.wui.auth
import ktp_controller.wui.auth_routes
import ktp_controller.wui.i18n
import ktp_controller.wui.invigilator.routes
import ktp_controller.wui.landing.routes
import ktp_controller.wui.live_updates.routes
import ktp_controller.wui.middleware
import ktp_controller.wui.utils
from ktp_controller import SETTINGS, is_prod_mode

__all__ = [
    "APP",
    "run",
]


_LOGGER = logging.getLogger(__name__)

_PUAVO_HOST_CRT_FILEPATH = "/etc/puavo/certs/hostorgcabundle.pem"
_PUAVO_HOST_KEY_FILEPATH = "/etc/puavo/certs/host.key"

_templates = fastapi.templating.Jinja2Templates(
    directory=os.path.join(os.path.dirname(__file__), "templates"),
    context_processors=[ktp_controller.wui.i18n.template_context_processor],
)
_templates.env.autoescape = True
_templates.env.add_extension("jinja2.ext.i18n")
_templates.env.install_null_translations(newstyle=True)  # type: ignore[attr-defined]


@contextlib.asynccontextmanager
async def _lifespan(app: fastapi.FastAPI) -> collections.abc.AsyncIterator[None]:
    _LOGGER.info("Starting KTP Controller WUI...")

    status_report_listener_task = asyncio.create_task(
        ktp_controller.wui.utils.raw_abitti2_stats_message_listener(
            app.state.live_update_registry
        )
    )

    puavo_fqdn = ktp_controller.os.get_puavo_fqdn()
    if puavo_fqdn:
        ktp_controller.networking.run(
            "enable_wui_reverse_proxy",
            "puavo",
            puavo_fqdn,
            _PUAVO_HOST_CRT_FILEPATH,
            _PUAVO_HOST_KEY_FILEPATH,
        )

    _LOGGER.info("Started KTP Controller WUI.")
    yield
    _LOGGER.info("Stopping KTP Controller WUI...")

    if puavo_fqdn:
        ktp_controller.networking.run("disable_wui_reverse_proxy", "puavo")

    status_report_listener_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await status_report_listener_task

    _LOGGER.info("Stopped KTP Controller WUI.")


APP = fastapi.FastAPI(
    lifespan=_lifespan,
    openapi_url=None if is_prod_mode() else "/openapi.json",
    docs_url=None if is_prod_mode() else "/docs",
    redoc_url=None if is_prod_mode() else "/redoc",
)
APP.state.live_update_registry = ktp_controller.wui.utils.BrowserSocketRegistry()
APP.add_middleware(ktp_controller.wui.middleware.OriginCheckMiddleware)
APP.add_middleware(ktp_controller.wui.middleware.SecurityHeadersMiddleware)
APP.add_middleware(ktp_controller.wui.middleware.RootPathFromHeaderMiddleware)
APP.include_router(ktp_controller.wui.invigilator.routes.router, prefix="/invigilator")
APP.include_router(ktp_controller.wui.actions.routes.router, prefix="/actions")
APP.include_router(ktp_controller.wui.auth_routes.router)
APP.include_router(ktp_controller.wui.landing.routes.router)
APP.include_router(ktp_controller.wui.live_updates.routes.router)
APP.mount(
    "/static",
    fastapi.staticfiles.StaticFiles(
        directory=os.path.join(os.path.dirname(ktp_controller.wui.__file__), "static")
    ),
    name="static",
)


@APP.exception_handler(ktp_controller.wui.auth.NotAuthenticatedError)
async def _handle_not_authenticated(
    request: fastapi.Request,
    exc: ktp_controller.wui.auth.NotAuthenticatedError,
) -> fastapi.Response:
    prefix = request.scope.get("root_path", "")
    is_htmx_request = request.headers.get("HX-Request") == "true"

    # request.url.path is already prefix-correct (nginx forwards the
    # full, un-stripped path - see
    # ktp_controller.networking.nginx.enable_wui_reverse_proxy), so only
    # the newly-built /login target needs the prefix prepended.
    #
    # For htmx requests, request.url.path is the htmx request's own
    # target (e.g. the /nav_status background poll), not the page the
    # browser is actually showing - redirecting back to it after login
    # produces a broken-looking partial page. htmx sends the browser's
    # real current-page URL in HX-Current-URL on every triggered request
    # by default; prefer that when present (same pattern as
    # ktp_controller.wui.live_updates.routes._get_nav_status).
    current_url = request.headers.get("HX-Current-URL") if is_htmx_request else None
    current_path = (
        urllib.parse.urlparse(current_url).path
        if current_url is not None
        else request.url.path
    )
    next_qs = urllib.parse.urlencode({"next": current_path})
    login_url = f"{prefix}/login?{next_qs}"

    if is_htmx_request:
        # htmx follows a 303 itself and swaps the resulting login page
        # into whatever small hx-target triggered the request (e.g. the
        # live-update poll), producing a broken partial render. HX-Redirect
        # tells htmx to perform a real browser navigation instead.
        return fastapi.Response(
            status_code=fastapi.status.HTTP_200_OK, headers={"HX-Redirect": login_url}
        )

    return fastapi.responses.RedirectResponse(
        url=login_url, status_code=fastapi.status.HTTP_303_SEE_OTHER
    )


@APP.exception_handler(httpx2.TransportError)
async def _handle_unreachable(
    request: fastapi.Request,
    exc: httpx2.TransportError,
) -> fastapi.Response:
    _LOGGER.warning("Failed to serve %s: %r", request.url.path, exc)

    # Fragments are left as they are, the page covers itself.
    if request.headers.get("HX-Request") == "true":
        return fastapi.Response(status_code=fastapi.status.HTTP_503_SERVICE_UNAVAILABLE)

    # Sets request.state.locale for the template.
    await ktp_controller.wui.i18n.get_locale(
        request, await ktp_controller.wui.auth.get_optional_session(request)
    )
    return _templates.TemplateResponse(
        request,
        name="unreachable.html.j2",
        status_code=fastapi.status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def run() -> int:
    uvicorn.run(
        "ktp_controller.wui.main:APP",
        host=SETTINGS.wui_host,
        port=SETTINGS.wui_port,
        reload=False,
    )

    return 0
