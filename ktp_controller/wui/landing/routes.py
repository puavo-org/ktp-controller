# Standard library imports
import dataclasses
import datetime
import logging
import os.path
import typing

# Third-party imports
import fastapi
import fastapi.responses
import fastapi.templating

# Internal imports
import ktp_controller.api.client
import ktp_controller.api.exam.schemas
import ktp_controller.os
import ktp_controller.utils
import ktp_controller.wui.auth
import ktp_controller.wui.i18n
import ktp_controller.wui.schemas
import ktp_controller.wui.students

# Relative imports
from . import info, schemas

__all__ = [
    "router",
    "get_abitti2_domain",
    "get_nav_severity",
    "get_puavo_fqdn",
]

_LOGGER = logging.getLogger(__name__)

router = fastapi.APIRouter(tags=["htmx"])
_thisdir = os.path.dirname(__file__)
_templates = fastapi.templating.Jinja2Templates(
    directory=[
        os.path.join(_thisdir, "templates"),
        os.path.join(os.path.dirname(_thisdir), "templates"),
    ],
    context_processors=[ktp_controller.wui.i18n.template_context_processor],
)
_templates.env.autoescape = True
_templates.env.add_extension("jinja2.ext.i18n")
_templates.env.install_null_translations(newstyle=True)  # type: ignore[attr-defined]
_templates.env.filters["localize_datetime"] = ktp_controller.wui.i18n.localize_datetime
_templates.env.filters["localize_date"] = ktp_controller.wui.i18n.localize_date
_templates.env.filters["localize_time"] = ktp_controller.wui.i18n.localize_time


@dataclasses.dataclass(frozen=True)
class _Card:
    key: str
    # None means every session that can reach the landing page at all
    # (i.e. holds wui.landing.view) sees this card. A future
    # role-specific card can require an additional permission here,
    # granted to only the relevant role via its own migration.
    required_permission: str | None


# Hardcoded until a "wui.actions.toggle-auto-control" permission and
# its action endpoint exist.
_CAN_TOGGLE_AUTO_CONTROL = False

# Cards shown on the landing page, in display order.
_CARDS = (
    _Card(key="controller_info", required_permission=None),
    _Card(key="abitti2_info", required_permission=None),
    _Card(key="host_info", required_permission=None),
    _Card(key="current_exam_package_info", required_permission=None),
    _Card(key="upcoming_exam_package_info", required_permission=None),
)


def _visible_card_keys(session: ktp_controller.wui.auth.Session) -> list[str]:
    return [
        card.key
        for card in _CARDS
        if card.required_permission is None
        or card.required_permission in session.permissions
    ]


def _format_cert_expiry_countdown(remaining: datetime.timedelta, locale: str) -> str:
    _ = ktp_controller.wui.i18n.get_gettext(locale)
    ngettext = ktp_controller.wui.i18n.get_ngettext(locale)
    if remaining <= datetime.timedelta(0):
        return _("Expired")
    if remaining.days >= 1:
        return ngettext("%(num)s day left", "%(num)s days left", remaining.days) % {
            "num": remaining.days
        }
    hours = remaining.seconds // 3600
    return ngettext("%(num)s hour left", "%(num)s hours left", hours) % {"num": hours}


def _get_abitti2_info(
    report: dict[str, typing.Any] | None,
    locale: str,
) -> schemas.Abitti2Info | None:
    now = ktp_controller.utils.utcnow()
    abitti2_info = info.get_abitti2_info(report, now)
    if (
        abitti2_info is not None
        and abitti2_info.cert_expires_at is not None
        and abitti2_info.cert_expiring_soon
    ):
        abitti2_info.cert_expiry_countdown_text = _format_cert_expiry_countdown(
            abitti2_info.cert_expires_at - now, locale
        )
    return abitti2_info


def get_abitti2_domain(report: dict[str, typing.Any] | None) -> str | None:
    if report is None:
        return None
    return typing.cast("str | None", report["abitti2"]["domain"])


def get_puavo_fqdn() -> str | None:
    # Best-effort: shown in the page footer, but its absence shouldn't
    # prevent the page from rendering.
    try:
        return ktp_controller.os.get_puavo_fqdn()
    except Exception:
        _LOGGER.exception("Failed to determine Puavo fqdn for page footer")
        return None


def _get_disk_space_stage_labels(
    _: typing.Callable[[str], str],
) -> dict[schemas.DiskSpaceStage, str]:
    # Insertion order is the rendering order.
    return {
        schemas.DiskSpaceStage.PLENTY: _("Plenty"),
        schemas.DiskSpaceStage.MODERATE: _("Moderate"),
        schemas.DiskSpaceStage.LOW: _("Low"),
        schemas.DiskSpaceStage.CRITICAL: _("Critical"),
    }


def _get_exam_package_state_labels(
    _: typing.Callable[[str], str],
) -> dict[ktp_controller.api.exam.schemas.ScheduledExamPackageState, str]:
    State = ktp_controller.api.exam.schemas.ScheduledExamPackageState
    return {
        State.READY: _("Ready"),
        State.RUNNING: _("Running"),
        State.STOPPING: _("Stopping"),
        State.STOPPED: _("Stopped"),
        State.ARCHIVED: _("Archived"),
    }


def get_nav_severity(
    report: dict[str, typing.Any] | None, locale: str
) -> ktp_controller.wui.schemas.Severity | None:
    return ktp_controller.wui.schemas.highest_severity(
        info.severity
        for info in (
            info.get_controller_info(report),
            _get_abitti2_info(report, locale),
            info.get_host_info(report),
            info.get_exam_package_info(report),
        )
        if info is not None
    )


@router.get("/", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_landing(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    report = await ktp_controller.api.client.get_last_status_report()
    upcoming_exam_packages = (
        await ktp_controller.api.client.get_upcoming_exam_packages()
    )

    request.state.locale = session.locale
    _ = ktp_controller.wui.i18n.get_gettext(session.locale)

    student_list_items = await ktp_controller.wui.students.get_student_list_items()
    student_state_counts = ktp_controller.wui.students.count_student_states(
        student_list_items
    )
    state_labels = ktp_controller.wui.students.get_student_state_labels(_)
    disk_space_stage_labels = _get_disk_space_stage_labels(_)

    context = {
        "user": session.username,
        "visible_card_keys": _visible_card_keys(session),
        "controller_info": info.get_controller_info(report),
        "abitti2_info": _get_abitti2_info(report, session.locale),
        "host_info": info.get_host_info(report),
        "current_exam_package_info": info.get_exam_package_info(report),
        "upcoming_exam_package_info": info.get_upcoming_exam_package_info(
            upcoming_exam_packages
        ),
        "exam_package_state_labels": _get_exam_package_state_labels(_),
        "nav_severity": get_nav_severity(report, session.locale),
        "current_path": request.url.path,
        "can_toggle_auto_control": _CAN_TOGGLE_AUTO_CONTROL,
        "student_state_counts": student_state_counts,
        "state_labels": state_labels,
        "disk_space_stage_labels": disk_space_stage_labels,
        "abitti2_domain": get_abitti2_domain(report),
        "puavo_fqdn": get_puavo_fqdn(),
    }

    # If the request comes from htmx, return only the pills partial
    if request.headers.get("HX-Request"):
        return _templates.TemplateResponse(
            request, name="partials/nav_student_state_counts.html.j2", context=context
        )

    # Otherwise return the full page
    return _templates.TemplateResponse(
        request, name="landing_index.html.j2", context=context
    )


@router.get("/controller_info", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_controller_info_card(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    report = await ktp_controller.api.client.get_last_status_report()

    request.state.locale = session.locale

    context = {
        "controller_info": info.get_controller_info(report),
        "can_toggle_auto_control": _CAN_TOGGLE_AUTO_CONTROL,
        "locale": session.locale,
    }
    return _templates.TemplateResponse(
        request, name="partials/controller_info_card.html.j2", context=context
    )


@router.get("/abitti2_info", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_abitti2_info_card(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    report = await ktp_controller.api.client.get_last_status_report()

    request.state.locale = session.locale

    context = {
        "abitti2_info": _get_abitti2_info(report, session.locale),
        "locale": session.locale,
    }
    return _templates.TemplateResponse(
        request, name="partials/abitti2_info_card.html.j2", context=context
    )


@router.get("/host_info", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_host_info_card(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    report = await ktp_controller.api.client.get_last_status_report()

    request.state.locale = session.locale
    _ = ktp_controller.wui.i18n.get_gettext(session.locale)

    context = {
        "host_info": info.get_host_info(report),
        "disk_space_stage_labels": _get_disk_space_stage_labels(_),
        "locale": session.locale,
    }
    return _templates.TemplateResponse(
        request, name="partials/host_info_card.html.j2", context=context
    )


@router.get("/current_exam_package", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_exam_package_card(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    report = await ktp_controller.api.client.get_last_status_report()

    request.state.locale = session.locale
    _ = ktp_controller.wui.i18n.get_gettext(session.locale)

    context = {
        "current_exam_package_info": info.get_exam_package_info(report),
        "exam_package_state_labels": _get_exam_package_state_labels(_),
        "locale": session.locale,
    }
    return _templates.TemplateResponse(
        request, name="partials/current_exam_package_card.html.j2", context=context
    )


@router.get("/upcoming_exam_package", response_class=fastapi.responses.HTMLResponse)
@ktp_controller.wui.auth.require_permission("wui.landing.view")
async def _get_upcoming_exam_package_card(
    request: fastapi.Request,
    session: ktp_controller.wui.auth.Session = fastapi.Depends(
        ktp_controller.wui.auth.get_current_session
    ),
) -> fastapi.responses.HTMLResponse:
    upcoming_exam_packages = (
        await ktp_controller.api.client.get_upcoming_exam_packages()
    )

    request.state.locale = session.locale
    _ = ktp_controller.wui.i18n.get_gettext(session.locale)

    context = {
        "upcoming_exam_package_info": info.get_upcoming_exam_package_info(
            upcoming_exam_packages
        ),
        "locale": session.locale,
    }
    return _templates.TemplateResponse(
        request, name="partials/upcoming_exam_package_card.html.j2", context=context
    )
