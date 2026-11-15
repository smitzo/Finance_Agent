"""email sign-in, manager/user roles and single sign-on

- Emails become unique across workspaces (case-insensitive): people sign in
  with email and password alone.
- Roles become viewer < user < manager < admin; former reviewers become managers.
- Companies can require SSO; auth_handoffs holds OIDC state and SSO tickets.

Revision ID: 0008_email_signin_roles_sso
Revises: 0007_tenant_scoped_identifiers
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0008_email_signin_roles_sso"
down_revision = "0007_tenant_scoped_identifiers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    shared = bind.execute(sa.text(
        "SELECT lower(email) AS email, string_agg(tenant_id || '/' || username, ', ') AS accounts "
        "FROM app_users GROUP BY lower(email) HAVING count(*) > 1"
    )).all()
    if shared:
        detail = "; ".join(f"{row.email}: {row.accounts}" for row in shared)
        raise RuntimeError(
            "Emails must be unique before sign-in by email can be enabled. Change or remove these "
            f"accounts first: {detail}"
        )

    op.execute("UPDATE app_users SET role = 'manager' WHERE role = 'reviewer'")
    op.execute("UPDATE user_sessions SET role = 'manager' WHERE role = 'reviewer'")
    op.alter_column("app_users", "role", server_default="user")
    op.create_index("uq_app_users_email_lower", "app_users", [sa.text("lower(email)")], unique=True)
    op.add_column("companies", sa.Column("sso_required", sa.Boolean(), server_default="false", nullable=False))
    op.create_table(
        "auth_handoffs",
        sa.Column("value_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("value_hash"),
    )


def downgrade() -> None:
    op.drop_table("auth_handoffs")
    op.drop_column("companies", "sso_required")
    op.drop_index("uq_app_users_email_lower", table_name="app_users")
    op.alter_column("app_users", "role", server_default="reviewer")
    op.execute("UPDATE app_users SET role = 'reviewer' WHERE role IN ('manager', 'user')")
    op.execute("UPDATE user_sessions SET role = 'reviewer' WHERE role IN ('manager', 'user')")
