"""add decision_message to circle_join_requests

Revision ID: 20261226_join_decision_message
Revises: 20261226_system_account
Create Date: 2026-12-26 13:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "20261226_join_decision_message"
down_revision = "20261226_system_account"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("circle_join_requests", sa.Column("decision_message", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("circle_join_requests", "decision_message")
