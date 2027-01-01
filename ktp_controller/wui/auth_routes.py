# Standard library imports
import logging
import os.path
import urllib.parse

# Third-party imports
import fastapi
import fastapi.responses
import fastapi.templating
import httpx2

# Internal imports
import ktp_controller.api.client
import ktp_controller.examomatic.koejajaka_token
import ktp_controller.redis
import ktp_controller.schemas
import ktp_controller.wui.landing.routes
from ktp_controller import SETTINGS

# Relative imports
from . import auth, i18n

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "router",
]

router = fastapi.APIRouter(tags=["auth"])

_thisdir = os.path.dirname(__file__)
_templates = fastapi.templating.Jinja2Templates(
    directory=os.path.join(_thisdir, "templates"),
    context_processors=[i18n.template_context_processor],
)
_templates.env.add_extension("jinja2.ext.i18n")
_templates.env.install_null_translations(newstyle=True)  # type: ignore[attr-defined]


async def _get_abitti2_domain() -> str | None:
    # Best-effort: shown on the login page, but its absence shouldn't
    # prevent logging in.
    try:
        report = await ktp_controller.api.client.get_last_status_report()
    except Exception:
        _LOGGER.exception("Failed to fetch last status report for login page")
        return None
    return ktp_controller.wui.landing.routes.get_abitti2_domain(report)


_DEFAULT_NEXT_PATH = "/invigilator/"


def _default_next(request: fastapi.Request) -> str:
    return str(request.scope.get("root_path", "")) + _DEFAULT_NEXT_PATH


_UNSAFE_NEXT_LEADING_CHARS = ("/", "\\")


def _is_safe_next_path(value: str) -> bool:
    """Checks whether `value` is safe to use as a post-login/locale redirect.

    A safe `next` is a plain same-origin path: exactly one leading "/"
    not followed by another "/" or a "\\" (both of which some browsers
    normalize into a protocol-relative "//host/..." URL even though
    urllib.parse doesn't treat backslash as a path separator), and
    carrying no scheme or network location of its own once parsed. ASCII
    tab/CR/LF are stripped first, matching the WHATWG URL spec's own
    input-cleanup step, since browsers do the same before resolving a
    URL - without this, "/\t/evil.example" would pass a naive check here
    but still resolve to "//evil.example" client-side.
    """
    stripped = value.translate({9: None, 10: None, 13: None})
    if not stripped.startswith("/") or stripped[1:2] in _UNSAFE_NEXT_LEADING_CHARS:
        return False
    split = urllib.parse.urlsplit(stripped)
    return not split.scheme and not split.netloc


def _sanitize_next(request: fastapi.Request, next: str | None) -> str:
    """Returns `next` if it's safe to redirect to, else the safe default.

    `next` is plain, untrusted user input at every call site in this
    module regardless of which code built the URL that put it there, so
    this always revalidates rather than trusting the caller.
    """
    if next and _is_safe_next_path(next):
        return next
    return _default_next(request)


# Slows down brute-forcing of the login form. Keyed by the immediate
# peer address; this app isn't behind nginx yet (see architecture
# notes), so there's no forwarded-for header to trust instead.
_LOGIN_RATE_LIMITER = ktp_controller.redis.RateLimiter("login", 10, 300)

# Role assigned to a session when no X-Koejajaka-Token header was sent.
_DEFAULT_USER_ROLE = ktp_controller.schemas.UserRole.INVIGILATOR


@router.get("/login", response_class=fastapi.responses.HTMLResponse)
async def _get_login(
    request: fastapi.Request,
    next: str | None = None,
    session: auth.Session | None = fastapi.Depends(auth.get_optional_session),
    locale: str = fastapi.Depends(i18n.get_locale),
) -> fastapi.responses.HTMLResponse:
    return _templates.TemplateResponse(
        request,
        name="login.html.j2",
        context={
            "next": _sanitize_next(request, next),
            "error": None,
            "session": session,
            "abitti2_domain": await _get_abitti2_domain(),
            "puavo_fqdn": ktp_controller.wui.landing.routes.get_puavo_fqdn(),
        },
    )


@router.post("/login")
async def _post_login(
    request: fastapi.Request,
    username: str = fastapi.Form(...),
    password: str = fastapi.Form(...),
    next: str | None = fastapi.Form(None),
    locale: str = fastapi.Depends(i18n.get_locale),
    x_koejajaka_token: str | None = fastapi.Header(None, alias="X-Koejajaka-Token"),
) -> fastapi.responses.Response:
    _ = i18n.get_gettext(locale)

    next = _sanitize_next(request, next)

    client_ip = request.client.host if request.client is not None else "unknown"
    if not await _LOGIN_RATE_LIMITER.hit(client_ip):
        _LOGGER.warning("login rate limit exceeded for %r", client_ip)
        return fastapi.responses.PlainTextResponse(
            _("Too many login attempts, please try again later."),
            status_code=fastapi.status.HTTP_429_TOO_MANY_REQUESTS,
        )

    user_role = _DEFAULT_USER_ROLE
    user_id: int | None = None
    if x_koejajaka_token is not None:
        try:
            koejajaka_token_payload = (
                await ktp_controller.examomatic.koejajaka_token.verify_koejajaka_token(
                    x_koejajaka_token
                )
            )
        except ktp_controller.examomatic.koejajaka_token.InvalidKoejajakaTokenError:
            _LOGGER.warning("invalid X-Koejajaka-Token on login attempt", exc_info=True)
            return fastapi.responses.PlainTextResponse(
                "Invalid X-Koejajaka-Token",
                status_code=fastapi.status.HTTP_400_BAD_REQUEST,
            )
        user_role = koejajaka_token_payload.ktpc_user_role
        user_id = koejajaka_token_payload.ktpc_user_id

    async def login_error(error: str, status_code: int) -> fastapi.responses.Response:
        return _templates.TemplateResponse(
            request,
            name="login.html.j2",
            context={
                "next": next,
                "error": error,
                "session": None,
                "abitti2_domain": await _get_abitti2_domain(),
                "puavo_fqdn": ktp_controller.wui.landing.routes.get_puavo_fqdn(),
            },
            status_code=status_code,
        )

    # Both need the API.
    try:
        if not await auth.authenticate(username, password):
            return await login_error(
                _("Incorrect username or password"),
                fastapi.status.HTTP_401_UNAUTHORIZED,
            )
        session_id = await auth.create_session(
            username, locale=locale, user_role=user_role, user_id=user_id
        )
    except httpx2.TransportError as e:
        _LOGGER.warning("Failed to log in %r: %r", username, e)
        return await login_error(
            _("No connection to the server"),
            fastapi.status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    response: fastapi.responses.Response = fastapi.responses.RedirectResponse(
        url=next, status_code=fastapi.status.HTTP_303_SEE_OTHER
    )
    response.set_cookie(
        auth.SESSION_COOKIE_NAME,
        session_id,
        httponly=True,
        secure=SETTINGS.session_cookie_secure,
        samesite="lax",
    )
    return response


@router.post("/logout")
async def _post_logout(request: fastapi.Request) -> fastapi.responses.Response:
    session_id = request.cookies.get(auth.SESSION_COOKIE_NAME)
    if session_id is not None:
        await auth.destroy_session(session_id)

    response: fastapi.responses.Response = fastapi.responses.RedirectResponse(
        url=request.scope.get("root_path", "") + "/login",
        status_code=fastapi.status.HTTP_303_SEE_OTHER,
    )
    response.delete_cookie(auth.SESSION_COOKIE_NAME)
    return response


@router.post("/locale")
async def _post_locale(
    request: fastapi.Request,
    locale: str = fastapi.Form(...),
    next: str | None = fastapi.Form(None),
    session: auth.Session | None = fastapi.Depends(auth.get_optional_session),
) -> fastapi.responses.Response:
    if locale not in SETTINGS.supported_locales:
        raise fastapi.HTTPException(
            status_code=fastapi.status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported locale",
        )

    if session is not None:
        await auth.set_session_locale(session.session_id, locale)

    return fastapi.responses.RedirectResponse(
        url=_sanitize_next(request, next),
        status_code=fastapi.status.HTTP_303_SEE_OTHER,
    )
