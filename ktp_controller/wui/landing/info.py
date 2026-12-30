"""Builds the information shown on the landing page from a status
report. Independent of the web framework, so that the TUI can use it
too.
"""

# Standard library imports
import datetime
import typing

# Internal imports
import ktp_controller.abitti2.utils
import ktp_controller.utils
from ktp_controller import DATADIR, WORKDIR

# Relative imports
from . import schemas

__all__ = [
    "get_abitti2_info",
    "get_controller_info",
    "get_exam_package_info",
    "get_host_info",
    "get_upcoming_exam_package_info",
    "get_upcoming_exam_package_info_from_report",
]

_CERT_EXPIRY_WARNING_THRESHOLD = datetime.timedelta(days=16)


def get_controller_info(
    report: dict[str, typing.Any] | None,
) -> schemas.ControllerInfo | None:
    if report is None:
        return None
    ktp_controller_report = report["ktp_controller"]
    return schemas.ControllerInfo(
        version=ktp_controller_report["version"],
        started_at=ktp_controller_report["started_at"],
        is_auto_control_enabled=ktp_controller_report["is_auto_control_enabled"],
        is_idle=ktp_controller_report["is_idle"],
        now=ktp_controller.utils.utcnow(),
    )


def get_abitti2_info(
    report: dict[str, typing.Any] | None, now: datetime.datetime
) -> schemas.Abitti2Info | None:
    """The certificate expiry countdown text is left for the caller to
    fill in, in the language it needs.
    """
    if report is None:
        return None
    cert = report["abitti2"].get("cert")
    abitti2_info = schemas.Abitti2Info(
        version=report["abitti2"]["version"],
        server_name=ktp_controller.abitti2.utils.parse_server_name(
            report["abitti2"]["domain"]
        ),
        cert_expires_at=cert["expires_at"] if cert else None,
    )
    # cert_expires_at above is validated/parsed into a real datetime by
    # pydantic, even though the raw report value is a JSON string.
    if abitti2_info.cert_expires_at is not None:
        remaining = abitti2_info.cert_expires_at - now
        abitti2_info.cert_expiring_soon = remaining < _CERT_EXPIRY_WARNING_THRESHOLD
    return abitti2_info


def _get_relevant_disk_usages(
    report: dict[str, typing.Any],
) -> list[dict[str, typing.Any]]:
    disk_usage_stats = report["os"].get("stats", {}).get("disk_usage")
    if not disk_usage_stats:
        return []
    return [
        entry
        for entry in disk_usage_stats
        if entry.get("dirpath") in {DATADIR, WORKDIR}
    ]


def _get_host_uptime(report: dict[str, typing.Any]) -> float | None:
    uptime = report["os"].get("stats", {}).get("uptime")
    return typing.cast("float | None", uptime)


def get_host_info(
    report: dict[str, typing.Any] | None,
) -> schemas.HostInfo | None:
    if report is None:
        return None
    disk_usages = _get_relevant_disk_usages(report)
    if disk_usages:
        free_bytes = [du["free"] for du in disk_usages]
        disk_space_stages = [
            schemas.calculate_disk_space_stage(fb) for fb in free_bytes
        ]
        most_critical_disk_space_stage = sorted(
            disk_space_stages, key=lambda dss: dss.rank
        )[-1]
    else:
        most_critical_disk_space_stage = None
    uptime = _get_host_uptime(report)
    # The uptime is as of the report, which can be a while ago.
    started_at = (
        datetime.datetime.fromisoformat(report["created_at"])
        - datetime.timedelta(seconds=uptime)
        if uptime is not None
        else None
    )
    return schemas.HostInfo(
        hostname=report["ktp_controller"]["settings"]["hostname"],
        puavo_os_image_release=report["os"]["puavo_os_image_release"],
        puavo_os_image_name=report["os"]["puavo_os_image_name"],
        free_disk_space_stage=most_critical_disk_space_stage,
        started_at=started_at,
        uptime=uptime,
    )


def get_exam_package_info(
    report: dict[str, typing.Any] | None,
) -> schemas.ExamPackageInfo | None:
    if report is None:
        return None
    exam_package = report["ktp_controller"].get("current_exam_package")
    if exam_package is None:
        return None
    return schemas.ExamPackageInfo(
        state=exam_package["state"],
        scheduled_start_time=exam_package["scheduled_start_time"],
        scheduled_end_time=exam_package["scheduled_end_time"],
        started_at=exam_package["started_at"],
        now=ktp_controller.utils.utcnow(),
    )


def get_upcoming_exam_package_info(
    upcoming_exam_packages: list[dict[str, typing.Any]],
) -> schemas.UpcomingExamPackageInfo | None:
    if not upcoming_exam_packages:
        return None
    first_upcoming_exam_package = upcoming_exam_packages[0]
    return schemas.UpcomingExamPackageInfo(
        start_time=first_upcoming_exam_package["start_time"],
        end_time=first_upcoming_exam_package["end_time"],
        locked=first_upcoming_exam_package["locked"],
        now=ktp_controller.utils.utcnow(),
    )


def get_upcoming_exam_package_info_from_report(
    report: dict[str, typing.Any] | None,
) -> schemas.UpcomingExamPackageInfo | None:
    if report is None:
        return None
    next_exam_packages = report["ktp_controller"].get("next_exam_packages")
    if not next_exam_packages:
        return None
    exam_package = next_exam_packages[0]
    return schemas.UpcomingExamPackageInfo(
        start_time=exam_package["scheduled_start_time"],
        end_time=exam_package["scheduled_end_time"],
        locked=exam_package["locked"],
        now=ktp_controller.utils.utcnow(),
    )
