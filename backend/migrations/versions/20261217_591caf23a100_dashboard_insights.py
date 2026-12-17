"""Persist AI-generated dashboard insights per month.

Revision ID: 591caf23a100
Revises: 9a6f0f239168
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from bank_poc.infrastructure.persistence.models import UTCDateTime

revision: str = "591caf23a100"
down_revision: str | Sequence[str] | None = "9a6f0f239168"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboard_insights",
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "recommendations",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("generated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("month", name=op.f("pk_dashboard_insights")),
    )


def downgrade() -> None:
    op.drop_table("dashboard_insights")
