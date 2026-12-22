"""Delete immediate scheduled tasks

The immediate trigger was removed before any release, but
development databases may still have such rows.

Revision ID: b3e8d5a1c704
Revises: 7c1f4a9b2e6d
Create Date: 2026-12-22 23:50:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3e8d5a1c704"
down_revision: str | Sequence[str] | None = "7c1f4a9b2e6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("DELETE FROM scheduled_task WHERE trigger_kind = 'immediate'")


def downgrade() -> None:
    """Downgrade schema."""
    # Deleted rows cannot be restored.
