"""remove roles table, add permission role column

Revision ID: 9d55980d2872
Revises: 1d7d0020650d
Create Date: 2026-12-09 22:12:44.758234

"""

import datetime
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9d55980d2872"
down_revision: str | Sequence[str] | None = "1d7d0020650d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The set of valid roles is now defined solely by
# ktp_controller.schemas.UserRole; permissions carry their role directly
# instead of going through the roles/role_permission tables being
# dropped here.
_permissions_table = sa.table(
    "permissions",
    sa.column("dbid", sa.Integer),
    sa.column("role", sa.String),
)
_roles_table = sa.table(
    "roles",
    sa.column("dbid", sa.Integer),
    sa.column("dbrow_created_at", sa.DateTime),
    sa.column("name", sa.String),
)
_role_permission_table = sa.table(
    "role_permission",
    sa.column("role_dbid", sa.Integer),
    sa.column("permission_dbid", sa.Integer),
)


def upgrade() -> None:
    """Upgrade schema."""
    conn = op.get_bind()

    op.add_column("permissions", sa.Column("role", sa.String(), nullable=True))

    # Backfill: every permission today belongs to exactly one role
    # (only "invigilator" has ever existed, see
    # alembic/versions/86b2a96381a6_add_wui_landing_view_permission.py's
    # comment), so this join is unambiguous.
    rows = conn.execute(
        sa.select(
            _role_permission_table.c.permission_dbid, _roles_table.c.name
        ).select_from(
            _role_permission_table.join(
                _roles_table,
                _role_permission_table.c.role_dbid == _roles_table.c.dbid,
            )
        )
    ).all()
    for permission_dbid, role_name in rows:
        conn.execute(
            sa.update(_permissions_table)
            .where(_permissions_table.c.dbid == permission_dbid)
            .values(role=role_name)
        )

    op.drop_table("role_permission")
    op.drop_index(op.f("ix_roles_dbrow_created_at"), table_name="roles")
    op.drop_index(op.f("ix_roles_name"), table_name="roles")
    op.drop_table("roles")

    with op.batch_alter_table("permissions") as batch_op:
        batch_op.alter_column("role", existing_type=sa.String(), nullable=False)
        batch_op.drop_index(op.f("ix_permissions_name"))
        batch_op.create_index(op.f("ix_permissions_name"), ["name"], unique=False)
        batch_op.create_index(op.f("ix_permissions_role"), ["role"], unique=False)
        batch_op.create_unique_constraint("uq_permissions_role_name", ["role", "name"])


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()

    op.create_table(
        "roles",
        sa.Column("dbid", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dbrow_created_at", sa.DateTime(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("dbid"),
    )
    op.create_index(
        op.f("ix_roles_dbrow_created_at"), "roles", ["dbrow_created_at"], unique=False
    )
    op.create_index(op.f("ix_roles_name"), "roles", ["name"], unique=True)
    op.create_table(
        "role_permission",
        sa.Column("role_dbid", sa.Integer(), nullable=False),
        sa.Column("permission_dbid", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["permission_dbid"], ["permissions.dbid"]),
        sa.ForeignKeyConstraint(["role_dbid"], ["roles.dbid"]),
        sa.PrimaryKeyConstraint("role_dbid", "permission_dbid"),
    )

    now = datetime.datetime.now(datetime.UTC)

    # Recreate one role row per distinct role value already present in
    # permissions, and re-link every permission to its role.
    role_names = (
        conn.execute(sa.select(_permissions_table.c.role).distinct()).scalars().all()
    )
    for role_name in role_names:
        conn.execute(
            sa.insert(_roles_table).values(dbrow_created_at=now, name=role_name)
        )
        role_dbid = conn.execute(
            sa.select(_roles_table.c.dbid).where(_roles_table.c.name == role_name)
        ).scalar_one()

        permission_dbids = (
            conn.execute(
                sa.select(_permissions_table.c.dbid).where(
                    _permissions_table.c.role == role_name
                )
            )
            .scalars()
            .all()
        )
        if permission_dbids:
            conn.execute(
                sa.insert(_role_permission_table),
                [
                    {"role_dbid": role_dbid, "permission_dbid": permission_dbid}
                    for permission_dbid in permission_dbids
                ],
            )

    with op.batch_alter_table("permissions") as batch_op:
        batch_op.drop_constraint("uq_permissions_role_name", type_="unique")
        batch_op.drop_index(op.f("ix_permissions_role"))
        batch_op.drop_index(op.f("ix_permissions_name"))
        batch_op.create_index(op.f("ix_permissions_name"), ["name"], unique=True)
        batch_op.drop_column("role")
