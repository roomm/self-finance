"""budget start month and ai settings

Revision ID: fb8e4bd5d4e2
Revises: 91550567d457
Create Date: 2026-12-16 15:56:46.790906

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fb8e4bd5d4e2"
down_revision: str | Sequence[str] | None = "91550567d457"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BUDGET_COLUMNS = ("id", "category_id", "limit_amount", "created_at", "updated_at")


def _budgets_table(month_column: str) -> sa.TableClause:
    return sa.table(
        "budgets",
        sa.column("id", sa.Integer),
        sa.column("category_id", sa.Integer),
        sa.column(month_column, sa.Date),
        sa.column("limit_amount", sa.Numeric(14, 2)),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )


def _create_budgets(month_column: str) -> None:
    op.create_table(
        "budgets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column(month_column, sa.Date(), nullable=False),
        sa.Column("limit_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"EXTRACT(DAY FROM {month_column}) = 1",
            name=op.f(f"ck_budgets_{month_column}_first_day"),
        ).ddl_if(dialect="postgresql"),
        sa.CheckConstraint(
            f"strftime('%d', {month_column}) = '01'",
            name=op.f(f"ck_budgets_{month_column}_first_day"),
        ).ddl_if(dialect="sqlite"),
        sa.CheckConstraint("limit_amount > 0", name=op.f("ck_budgets_limit_positive")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_budgets_category_id_categories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budgets")),
        sa.UniqueConstraint(
            "category_id",
            month_column,
            name=op.f(f"uq_budgets_category_id_{month_column}"),
        ),
    )


def _rename_budget_month(old: str, new: str) -> None:
    # The table is recreated (its CHECK constraints name the column), keeping rows
    conn = op.get_bind()
    old_table = _budgets_table(old)
    rows = [
        {**{name: row[name] for name in BUDGET_COLUMNS}, new: row[old]}
        for row in conn.execute(sa.select(old_table)).mappings()
    ]
    op.drop_table("budgets")
    _create_budgets(new)
    if rows:
        op.bulk_insert(_budgets_table(new), rows)
        if conn.dialect.name == "postgresql":
            conn.execute(
                sa.text(
                    "SELECT setval(pg_get_serial_sequence('budgets', 'id'), "
                    "(SELECT MAX(id) FROM budgets))"
                )
            )


def upgrade() -> None:
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column(
            "llm_provider",
            sa.Enum(
                "none",
                "openrouter",
                "llamacpp",
                name="llm_provider",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column("openrouter_model", sa.String(length=200), nullable=True),
        sa.Column("llamacpp_model", sa.String(length=200), nullable=True),
        sa.Column(
            "confidence_threshold", sa.Numeric(precision=4, scale=3), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence_threshold IS NULL OR "
            "(confidence_threshold >= 0 AND confidence_threshold <= 1)",
            name=op.f("ck_ai_settings_confidence_threshold_range"),
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_ai_settings_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_settings")),
    )
    _rename_budget_month("month", "start_month")


def downgrade() -> None:
    _rename_budget_month("start_month", "month")
    op.drop_table("ai_settings")
