"""remove users and user_role tables

Revision ID: 1d7d0020650d
Revises: 512eed00c052
Create Date: 2026-12-09 21:48:44.884553

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1d7d0020650d"
down_revision: str | Sequence[str] | None = "512eed00c052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_table("user_role")
    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_index(op.f("ix_users_dbrow_created_at"), table_name="users")
    op.drop_table("users")


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        "users",
        sa.Column("dbid", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dbrow_created_at", sa.DateTime(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("dbid"),
    )
    op.create_index(
        op.f("ix_users_dbrow_created_at"), "users", ["dbrow_created_at"], unique=False
    )
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)
    op.create_table(
        "user_role",
        sa.Column("user_dbid", sa.Integer(), nullable=False),
        sa.Column("role_dbid", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_dbid"],
            ["roles.dbid"],
        ),
        sa.ForeignKeyConstraint(
            ["user_dbid"],
            ["users.dbid"],
        ),
        sa.PrimaryKeyConstraint("user_dbid", "role_dbid"),
    )
