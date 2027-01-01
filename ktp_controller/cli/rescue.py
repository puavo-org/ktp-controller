# Standard library imports
import logging
import os
import signal
import subprocess

# Third-party imports
import sqlalchemy
import sqlalchemy.orm

# Internal imports
import ktp_controller.abitti2.client
import ktp_controller.agent.answers
import ktp_controller.agent.files
import ktp_controller.api.exam.routes
import ktp_controller.api.models
import ktp_controller.examomatic.client
from ktp_controller import SETTINGS

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "run",
]


# States of the current exam package from which there might be
# answers in Abitti2 worth saving before aborting it.
_DOWNLOADABLE_STATES = frozenset({"running", "stopping", "stopped"})


def _confirm() -> bool:
    answer = input(
        """
          🆘                       🆘
        🆘🆘🆘 Operation RESCUE! 🆘🆘🆘
          🆘                       🆘

This command
        • Stops the KTP Controller 🔌
        • Removes the current and next exam packages 🔥
        • Transfers current answers from Abitti2 to Exam-O-Matic 🚑
        • Resets Abitti2 🤯
        • Wipes all cached exam files and exam package files 🧹

This operation cannot be undone and cannot be canceled with Ctrl+C.

        🤞🤞

Type 'RESCUE' to proceed: """
    )
    return answer.strip() == "RESCUE"


def _get_supervisor_conf_filepath() -> str:
    supervisor_conf_filepath = os.environ.get("_KTPC_SUPERVISOR_CONF")
    if supervisor_conf_filepath is None:
        raise RuntimeError(
            "_KTPC_SUPERVISOR_CONF is not set; rescue must be run via "
            "aux/launcher, e.g. './dev-run rescue', not invoked bare"
        )
    return supervisor_conf_filepath


def _stop_manager_processes() -> None:
    subprocess.check_output(
        [
            "supervisorctl",
            "-c",
            _get_supervisor_conf_filepath(),
            "stop",
            "ktp-controller-wui",
            "ktp-controller-agent",
            "ktp-controller-api",
        ]
    )


def _create_session_maker() -> sqlalchemy.orm.sessionmaker[sqlalchemy.orm.Session]:
    engine = sqlalchemy.create_engine(
        f"sqlite:///{SETTINGS.db_path}",
        connect_args={
            "check_same_thread": False,
        },
    )
    return sqlalchemy.orm.sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _get_current_exam_package_external_id_and_state(
    session_maker: sqlalchemy.orm.sessionmaker[sqlalchemy.orm.Session],
) -> tuple[str, str | None] | None:
    with session_maker() as db:
        db_exam_package = (
            db.query(ktp_controller.api.models.ScheduledExamPackage)
            .filter_by(current=True)
            .one_or_none()
        )
        if db_exam_package is None:
            return None
        return db_exam_package.external_id, db_exam_package.state


def _delete_current_and_next_exam_packages(
    session_maker: sqlalchemy.orm.sessionmaker[sqlalchemy.orm.Session],
) -> list[str]:
    with session_maker() as db:
        return ktp_controller.api.exam.routes.delete_current_and_next_exam_packages(db)


def _shutdown_supervisord() -> None:
    subprocess.check_output(
        ["supervisorctl", "-c", _get_supervisor_conf_filepath(), "shutdown"]
    )


def _is_supervisord_running() -> bool:
    try:
        subprocess.check_output(
            ["supervisorctl", "-c", _get_supervisor_conf_filepath(), "version"]
        )
    except subprocess.CalledProcessError:
        return False

    return True


async def _save_answers() -> None:
    session_maker = _create_session_maker()
    current_exam_package = _get_current_exam_package_external_id_and_state(
        session_maker
    )

    answers_file_path: str | None = None

    if current_exam_package is not None:
        external_id, state = current_exam_package

        if state in _DOWNLOADABLE_STATES:
            _LOGGER.warning(
                "Downloading final answers for exam package %r...", external_id
            )
            (
                answers_file_path,
                _,
            ) = await ktp_controller.agent.answers.download_answers_file(
                exam_package_external_id=external_id,
                is_final=ktp_controller.examomatic.client.IsFinal.TRUE,
            )

    if answers_file_path is not None:
        _LOGGER.warning("Uploading answers file %r...", answers_file_path)
        await ktp_controller.agent.answers.upload_answers_file(answers_file_path)


async def run() -> None:
    """Break-glass emergency command: stops KTP Controller, saves the
    answers of the current exam package, removes the current and next
    exam packages, resets Abitti2, wipes all cached exam data and
    shuts down the KTP Controller.

    The API process (and with it, every normal code path for talking
    to the database, Abitti2 or Exam-O-Matic) is stopped partway
    through this, so everything here calls the same underlying
    library functions the agent/API use internally, directly, instead
    of going through them.

    """
    if not _is_supervisord_running():
        _LOGGER.warning("KTP Controller is not running.")
        return

    if not _confirm():
        _LOGGER.warning("Rescue aborted: confirmation declined.")
        return

    signal.signal(signal.SIGINT, signal.SIG_IGN)

    _LOGGER.warning("Rescue operation started.")

    had_critical_errors = False

    _LOGGER.warning("Stopping manager processes...")
    try:
        _stop_manager_processes()
    except Exception as stop_error:
        had_critical_errors = True
        _LOGGER.critical(
            "Failed to stop some of the manager processes! "
            "Continuing the rescue regardless, but the still-running "
            "manager processes might make the rest of the rescue "
            "more difficult. "
            "The error was: %s",
            stop_error,
        )
    else:
        _LOGGER.warning("Stopped manager processes: Web UI, Agent and API.")

    _LOGGER.warning("Clean up files...")
    try:
        await ktp_controller.agent.files.cleanup_files()
    except Exception as cleanup_error:
        had_critical_errors = True
        _LOGGER.critical("Failed to clean up files: %s", cleanup_error)
    else:
        _LOGGER.warning("Cleaned up files.")

    _LOGGER.warning("Saving answers...")
    try:
        await _save_answers()
    except Exception as save_error:
        had_critical_errors = True
        _LOGGER.critical("Failed to save answers: %s", save_error)
    else:
        _LOGGER.warning("Saved answers.")

    _LOGGER.warning("Removing current and next exam packages...")
    try:
        deleted_external_ids = _delete_current_and_next_exam_packages(
            _create_session_maker()
        )
    except Exception as delete_error:
        had_critical_errors = True
        _LOGGER.critical(
            "Failed to remove current and next exam packages: %s", delete_error
        )
    else:
        _LOGGER.warning(
            "Removed %d exam packages: %r",
            len(deleted_external_ids),
            deleted_external_ids,
        )

    _LOGGER.warning("Resetting Abitti2...")
    try:
        await ktp_controller.abitti2.client.reset()
    except Exception as reset_error:
        had_critical_errors = True
        _LOGGER.critical("Failed to reset Abitti2: %s", reset_error)
    else:
        _LOGGER.warning("Abitti2 is now reset.")

    _LOGGER.warning("Wiping all cached exam files...")
    try:
        deleted_exam_file_count = ktp_controller.agent.files.delete_exam_files()
    except Exception as wipe_error:
        had_critical_errors = True
        _LOGGER.critical("Failed to wipe cached exam files: %s", wipe_error)
    else:
        _LOGGER.warning("Wiped %d cached exam files.", deleted_exam_file_count)

    _LOGGER.warning("Wiping all cached exam package files...")
    try:
        deleted_exam_package_file_count = (
            ktp_controller.agent.files.delete_exam_package_files()
        )
    except Exception as wipe_error:
        had_critical_errors = True
        _LOGGER.critical("Failed to wipe cached exam package files: %s", wipe_error)
    else:
        _LOGGER.warning(
            "Wiped %d cached exam package files.", deleted_exam_package_file_count
        )

    _LOGGER.warning("Shutting down KTP Controller...")
    try:
        _shutdown_supervisord()
    except Exception as shutdown_error:
        had_critical_errors = True
        _LOGGER.exception("Failed to shut down KTP Controller: %s", shutdown_error)
    else:
        _LOGGER.warning("Shut down KTP Controller.")

    if had_critical_errors:
        _LOGGER.critical(
            "Critical errors were encountered during the rescue operation, "
            "but KTP Controller might still be ready for a fresh start."
        )
    else:
        _LOGGER.warning("KTP Controller is now ready for a fresh start.")

    _LOGGER.warning("Rescue operation finished.")
