"""add users.is_system and record who decided a circle join request

Revision ID: 20261226_system_account
Revises: 20261125_appraisal_release_year
Create Date: 2026-12-26 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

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


def downgrade():
    op.drop_constraint(
        "fk_circle_join_requests_decided_by_id_users", "circle_join_requests", type_="foreignkey"
    )
    op.drop_column("circle_join_requests", "decided_at")
    op.drop_column("circle_join_requests", "decided_by_id")
    op.drop_column("users", "is_system")
