"""Track application follow-ups and status history.

Revision ID: 0003_application_history
Revises: 0002_salary_period
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_application_history"
down_revision: Union[str, None] = "0002_salary_period"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    application_status = postgresql.ENUM(
        "saved",
        "applied",
        "interview",
        "offer",
        "rejected",
        name="application_status",
        create_type=False,
    )
    op.add_column(
        "applications",
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "application_status_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "application_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("from_status", application_status, nullable=True),
        sa.Column("to_status", application_status, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_application_status_events_application_id",
        "application_status_events",
        ["application_id"],
    )
    op.execute(
        """
        INSERT INTO application_status_events
            (id, application_id, from_status, to_status, created_at)
        SELECT gen_random_uuid(), id, NULL, status, created_at
        FROM applications
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_application_status_events_application_id",
        table_name="application_status_events",
    )
    op.drop_table("application_status_events")
    op.drop_column("applications", "follow_up_at")
