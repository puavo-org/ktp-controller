"""Add Event

Revision ID: 7c1f4a9b2e6d
Revises: 40035db8e444
Create Date: 2026-12-22 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c1f4a9b2e6d"
down_revision: str | Sequence[str] | None = "40035db8e444"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXED_COLUMNS = ("dbrow_created_at", "type", "subject_id")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "event",
        sa.Column("dbid", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dbrow_created_at", sa.DateTime(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("dbid"),
    )
    for column in _INDEXED_COLUMNS:
        op.create_index(op.f(f"ix_event_{column}"), "event", [column], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    for column in _INDEXED_COLUMNS:
        op.drop_index(op.f(f"ix_event_{column}"), table_name="event")
    op.drop_table("event")
