"""Never reuse scheduled task dbids

Revision ID: 5d2e9f7a1b83
Revises: b3e8d5a1c704
Create Date: 2026-12-23 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5d2e9f7a1b83"
down_revision: str | Sequence[str] | None = "b3e8d5a1c704"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _recreate_scheduled_task(*, autoincrement: bool) -> None:
    # SQLite cannot alter this in place, the table has to be rebuilt.
    with op.batch_alter_table(
        "scheduled_task",
        recreate="always",
        table_kwargs={"sqlite_autoincrement": autoincrement},
    ):
        pass


def upgrade() -> None:
    """Upgrade schema."""
    _recreate_scheduled_task(autoincrement=True)


def downgrade() -> None:
    """Downgrade schema."""
    _recreate_scheduled_task(autoincrement=False)
