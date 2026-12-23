from __future__ import annotations

# Standard library imports
import datetime
import typing
import uuid

# Third-party imports
import sqlalchemy
import sqlalchemy.orm
from sqlalchemy.orm import Mapped, mapped_column

# Internal imports
import ktp_controller.utils

__all__ = [
    # Types:
    "Base",
    "Event",
    "ExamFileInfo",
    "ExamInfo",
    "Permission",
    "ScheduledExam",
    "ScheduledExamPackage",
    "ScheduledTask",
    "StatusReport",
    "UTCDateTime",
]


# Types:


class UTCDateTime(sqlalchemy.TypeDecorator[datetime.datetime]):
    """A DateTime column that always stores and returns the UTC instant.

    The underlying column stays a plain (timezone-naive) DateTime, so
    no schema migration is needed. A timezone-aware value assigned to
    it, from anywhere (not just via a Pydantic-validated schema), is
    converted to UTC before being stored; a naive value is rejected,
    since there would be no way to tell which instant it refers to. A
    value read back from the DB is always returned as timezone-aware
    UTC.
    """

    impl = sqlalchemy.DateTime
    cache_ok = True

    def process_bind_param(
        self,
        value: datetime.datetime | None,
        dialect: sqlalchemy.engine.interfaces.Dialect,
    ) -> datetime.datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime is not allowed", value)
        return value.astimezone(datetime.UTC).replace(tzinfo=None)

    def process_result_value(
        self,
        value: datetime.datetime | None,
        dialect: sqlalchemy.engine.interfaces.Dialect,
    ) -> datetime.datetime | None:
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=datetime.UTC)
        return value


Base = sqlalchemy.orm.declarative_base()


class ExamFileInfo(Base):  # type: ignore
    __tablename__ = "exam_file_info"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
    )

    external_id: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
        unique=True,
    )
    name: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
    )
    size: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
    )
    sha256: Mapped[str] = mapped_column(
        sqlalchemy.String(64),
        nullable=False,
    )
    decrypt_code: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
    )
    modified_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
    )

    scheduled_exam: Mapped[ScheduledExam | None] = sqlalchemy.orm.relationship(
        back_populates="exam_file_info"
    )


class ScheduledExam(Base):  # type: ignore
    __tablename__ = "scheduled_exam"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    exam_file_info_dbid: Mapped[int] = mapped_column(
        sqlalchemy.ForeignKey("exam_file_info.dbid"),
        default=None,
        nullable=False,
    )
    scheduled_exam_package_dbid: Mapped[int | None] = mapped_column(
        sqlalchemy.ForeignKey("scheduled_exam_package.dbid"),
        default=None,
        nullable=True,
    )

    external_id: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
        unique=True,
    )
    exam_title: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
    )
    start_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
    )
    end_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
    )
    modified_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
    )

    scheduled_exam_package: Mapped[ScheduledExamPackage | None] = (
        sqlalchemy.orm.relationship(back_populates="scheduled_exams")
    )
    exam_file_info: Mapped[ExamFileInfo] = sqlalchemy.orm.relationship(
        back_populates="scheduled_exam"
    )


class ScheduledExamPackage(Base):  # type: ignore
    __tablename__ = "scheduled_exam_package"
    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    external_id: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
        unique=True,
    )
    start_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
    )
    end_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
    )
    lock_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    locked: Mapped[bool] = mapped_column(
        sqlalchemy.Boolean,
        nullable=False,
    )

    current: Mapped[bool] = mapped_column(
        sqlalchemy.Boolean,
        default=False,
        nullable=False,
    )

    state: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=True,
    )
    state_changed_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    started_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    archived_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    aborted_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=True,
    )

    scheduled_exams: Mapped[list[ScheduledExam]] = sqlalchemy.orm.relationship(
        back_populates="scheduled_exam_package"
    )
    __table_args__ = (
        sqlalchemy.CheckConstraint(
            current.in_([0, 1]), name="ck_scheduled_exam_package_current"
        ),
        # There can never be more than one true value
        sqlalchemy.Index(
            "ix_scheduled_exam_package_current",
            current,
            unique=True,
            sqlite_where=(current == 1),
        ),
    )


class ScheduledTask(Base):  # type: ignore
    __tablename__ = "scheduled_task"
    # A dbid must never be reused: the event log refers to tasks by it,
    # also after their rows are gone.
    __table_args__ = (
        # There can be only one pending or running task of each type.
        sqlalchemy.Index(
            "ix_scheduled_task_one_active_per_type",
            "task_type",
            unique=True,
            sqlite_where=sqlalchemy.text("state IN ('pending', 'running')"),
        ),
        {"sqlite_autoincrement": True},
    )

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    uuid: Mapped[str] = mapped_column(
        sqlalchemy.String,
        default=lambda: str(uuid.uuid4()),
        nullable=False,
        unique=True,
        index=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    # The set of valid values is defined solely by
    # ktp_controller.scheduled_tasks.ScheduledTaskType; this column is
    # intentionally a plain string, matching how enum-like columns are
    # done elsewhere (see Permission.role above).
    task_type: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )
    # ktp_controller.scheduled_tasks.ScheduledTaskPayload, task_type-specific.
    payload: Mapped[dict[str, typing.Any]] = mapped_column(
        sqlalchemy.JSON,
        nullable=False,
    )

    # ktp_controller.scheduled_tasks.ScheduledTaskTriggerKind, plain string
    # for the same reason as task_type above.
    trigger_kind: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )
    # ktp_controller.scheduled_tasks.ScheduledTaskTrigger, full detail.
    trigger: Mapped[dict[str, typing.Any]] = mapped_column(
        sqlalchemy.JSON,
        nullable=False,
    )
    # Denormalized out of `trigger` so a due-task query can filter on
    # it in SQL without parsing JSON per row.
    not_before: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime,
        nullable=True,
        index=True,
    )

    # ktp_controller.scheduled_tasks.ScheduledTaskState, plain string for
    # the same reason as task_type above.
    state: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )
    state_changed_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
    )
    started_at: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    finished_at: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime,
        nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(
        sqlalchemy.String,
        nullable=True,
    )
    # Audit only, not enforced against any user/role table.
    created_by: Mapped[str | None] = mapped_column(
        sqlalchemy.String,
        nullable=True,
    )


class Event(Base):  # type: ignore
    """Append-only history. Rows are never updated, only deleted by age."""

    __tablename__ = "event"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    uuid: Mapped[str] = mapped_column(
        sqlalchemy.String,
        default=lambda: str(uuid.uuid4()),
        nullable=False,
        unique=True,
        index=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )
    # ktp_controller.events.EventType
    type: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )
    # Command UUID or scheduled task dbid, depending on type.
    subject_id: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )
    actor: Mapped[str | None] = mapped_column(
        sqlalchemy.String,
        nullable=True,
    )
    data: Mapped[dict[str, typing.Any]] = mapped_column(
        sqlalchemy.JSON,
        nullable=False,
    )


class ExamInfo(Base):  # type: ignore
    __tablename__ = "exam_info"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    request_id: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
        unique=True,
    )

    raw_data: Mapped[dict[str, typing.Any]] = mapped_column(
        sqlalchemy.JSON,
        nullable=False,
    )


class StatusReport(Base):  # type: ignore
    __tablename__ = "status_report"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    raw_data: Mapped[dict[str, typing.Any]] = mapped_column(
        sqlalchemy.JSON,
        nullable=False,
    )


class Permission(Base):  # type: ignore
    __tablename__ = "permissions"

    dbid: Mapped[int] = mapped_column(
        sqlalchemy.Integer,
        nullable=False,
        primary_key=True,
        autoincrement=True,
    )
    dbrow_created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime,
        default=ktp_controller.utils.utcnow,
        nullable=False,
        index=True,
    )

    # The set of valid roles is defined solely by
    # ktp_controller.schemas.UserRole; this column is intentionally a
    # plain string (not a DB-level enum/check constraint), matching how
    # `name` below isn't DB-constrained to a fixed set either.
    role: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        sqlalchemy.String,
        nullable=False,
        index=True,
    )

    __table_args__ = (
        sqlalchemy.UniqueConstraint("role", "name", name="uq_permissions_role_name"),
    )
