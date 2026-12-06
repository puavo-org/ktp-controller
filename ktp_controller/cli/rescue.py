# Standard library imports
import logging
import os
import subprocess

# Third-party imports
import sqlalchemy
import sqlalchemy.orm

# Internal imports
import ktp_controller.abitti2.client
import ktp_controller.agent.answers
import ktp_controller.api.exam.routes
import ktp_controller.api.models
import ktp_controller.examomatic.client
import ktp_controller.files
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
        "This stops KTP Controller, aborts the current exam package, "
        "saves current answers to Exam-O-Matic, resets Abitti2, "
        "and wipes all cached exam data. This cannot be undone.\n"
        "Type 'yes' to proceed: "
    )
    return answer.strip() == "yes"


def _get_supervisor_conf_filepath() -> str:
    supervisor_conf_filepath = os.environ.get("_KTPC_SUPERVISOR_CONF")
    if supervisor_conf_filepath is None:
        raise RuntimeError(
            "_KTPC_SUPERVISOR_CONF is not set; rescue must be run via "
            "aux/launcher, e.g. './dev-run rescue', not invoked bare"
        )
    return supervisor_conf_filepath


def _stop_manager_processes() -> None:
    subprocess.check_call(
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


def _abort_current_exam_package(
    session_maker: sqlalchemy.orm.sessionmaker[sqlalchemy.orm.Session],
    external_id: str,
) -> None:
    with session_maker() as db:
        db_exam_package = (
            db.query(ktp_controller.api.models.ScheduledExamPackage)
            .filter_by(external_id=external_id)
            .one()
        )
        ktp_controller.api.exam.routes.abort_current_exam_package(db, db_exam_package)


def _shutdown_supervisord() -> None:
    subprocess.check_call(
        ["supervisorctl", "-c", _get_supervisor_conf_filepath(), "shutdown"]
    )


async def run() -> None:
    """Break-glass emergency command: stops KTP Controller, saves and
    aborts the current exam package, resets Abitti2, wipes all cached
    exam data and shuts down the KTP Controller.

    The API process (and with it, every normal code path for talking
    to the database, Abitti2 or Exam-O-Matic) is stopped partway
    through this, so everything here calls the same underlying
    library functions the agent/API use internally, directly, instead
    of going through them.

    """
    if not _confirm():
        _LOGGER.warning("Rescue aborted: confirmation declined.")
        return

    try:
        _LOGGER.warning("Rescue confirmed. Stopping manager processes...")
        _stop_manager_processes()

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

            _LOGGER.warning("Aborting exam package %r...", external_id)
            _abort_current_exam_package(session_maker, external_id)

        if answers_file_path is not None:
            _LOGGER.warning("Uploading answers file %r...", answers_file_path)
            await ktp_controller.agent.answers.upload_answers_file(answers_file_path)

        _LOGGER.warning("Resetting Abitti2...")
        await ktp_controller.abitti2.client.reset()

        _LOGGER.warning("Wiping all cached exam data...")
        ktp_controller.files.delete_exam_files()
        ktp_controller.files.delete_exam_package_files()
    finally:
        _LOGGER.warning("Shutting down KTP Controller...")
        _shutdown_supervisord()
