"""add users.is_system and record who decided a circle join request

Revision ID: 20261226_system_account
Revises: 20261125_appraisal_release_year
Create Date: 2026-12-26 12:00:00.000000

"""

import secrets

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from werkzeug.security import generate_password_hash

# revision identifiers, used by Alembic.
revision = "20261226_system_account"
down_revision = "20261125_appraisal_release_year"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "circle_join_requests",
        sa.Column("decided_by_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("circle_join_requests", sa.Column("decided_at", sa.DateTime(), nullable=True))
    op.create_foreign_key(
        "fk_circle_join_requests_decided_by_id_users",
        "circle_join_requests",
        "users",
        ["decided_by_id"],
        ["id"],
    )

    # A row left by an earlier downgrade only needs its flag back.
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO users (
                id, email, password_hash, first_name, last_name, about_me,
                email_confirmed, digest_frequency, is_system, created_at
            )
            VALUES (
                :id, :email, :password_hash, 'Meutch', 'Team', '',
                false, 'none', true, now()
            )
            ON CONFLICT (id) DO UPDATE SET is_system = true
            """
        ),
        {
            "id": "6d657574-6368-4000-8000-000000000001",
            "email": "system@meutch.invalid",
            "password_hash": generate_password_hash(secrets.token_urlsafe(32)),
        },
    )


def downgrade():
    # The system account stays, since messages may refer to it.
    op.drop_constraint(
        "fk_circle_join_requests_decided_by_id_users", "circle_join_requests", type_="foreignkey"
    )
    op.drop_column("circle_join_requests", "decided_at")
    op.drop_column("circle_join_requests", "decided_by_id")
    op.drop_column("users", "is_system")
