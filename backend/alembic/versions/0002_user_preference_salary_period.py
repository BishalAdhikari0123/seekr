"""Add salary period to user preferences.

Revision ID: 0002_salary_period
Revises: 0001_initial
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_salary_period"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_preferences",
        sa.Column("salary_period", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "salary_period")
