from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, func, inspect, select

from bank_poc.infrastructure.persistence.models import (
    Base,
    CategoryModel,
    CategoryRuleModel,
)
from tests.conftest import alembic_config


def test_migrations_match_models(engine: Engine) -> None:
    with engine.connect() as conn:
        context = MigrationContext.configure(
            conn, opts={"compare_server_default": True}
        )
        diff = compare_metadata(context, Base.metadata)

    assert diff == []


def test_downgrade_to_base_and_upgrade_again(empty_database_url: str) -> None:
    cfg = alembic_config(empty_database_url)
    engine = create_engine(empty_database_url)
    try:
        command.upgrade(cfg, "head")
        assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())

        command.downgrade(cfg, "base")
        assert inspect(engine).get_table_names() == ["alembic_version"]

        command.upgrade(cfg, "head")
        assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_default_rules_are_seeded_and_removed(empty_database_url: str) -> None:
    cfg = alembic_config(empty_database_url)
    engine = create_engine(empty_database_url)

    def rule_count() -> int:
        with engine.connect() as conn:
            return conn.scalar(select(func.count()).select_from(CategoryRuleModel)) or 0

    try:
        command.upgrade(cfg, "head")
        assert rule_count() >= 100

        # The revision before the seed
        command.downgrade(cfg, "d6ddd088d4bc")
        assert rule_count() == 0

        command.upgrade(cfg, "head")
        assert rule_count() >= 100
    finally:
        engine.dispose()


def test_clothing_store_rules_become_regexes(empty_database_url: str) -> None:
    cfg = alembic_config(empty_database_url)
    engine = create_engine(empty_database_url)

    def rules() -> set[tuple[str, str]]:
        with engine.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT match_type, pattern FROM category_rules")
            )
            return {(row[0], row[1]) for row in rows}

    seeded = {("contains", "H&M"), ("contains", "PULL&BEAR")}
    fixed = {
        ("regex", r"\bH(?: ?& ?| )M\b"),
        ("regex", r"\bPULL ?(?:&|AND)? ?BEAR\b"),
    }
    try:
        command.upgrade(cfg, "head")
        upgraded = rules()
        # The revision before the fix
        command.downgrade(cfg, "dbe4551608e5")
        downgraded = rules()
    finally:
        engine.dispose()

    assert fixed <= upgraded
    assert not seeded & upgraded
    assert seeded <= downgraded
    assert not fixed & downgraded


def _budgets(month_column: str) -> sa.TableClause:
    return sa.table(
        "budgets",
        sa.column("id", sa.Integer),
        sa.column("category_id", sa.Integer),
        sa.column(month_column, sa.Date),
        sa.column("limit_amount", sa.Numeric(14, 2)),
    )


def test_budgets_keep_their_rows_when_renaming_the_month(
    empty_database_url: str,
) -> None:
    cfg = alembic_config(empty_database_url)
    engine = create_engine(empty_database_url)

    def add_budget(month_column: str, month: date, limit: int) -> None:
        with engine.begin() as conn:
            category_id = conn.scalar(select(func.min(CategoryModel.id)))
            conn.execute(
                sa.insert(_budgets(month_column)).values(
                    {
                        "category_id": category_id,
                        month_column: month,
                        "limit_amount": limit,
                    }
                )
            )

    def budgets(month_column: str) -> list[tuple[int, date, Decimal]]:
        table = _budgets(month_column)
        with engine.connect() as conn:
            rows = conn.execute(
                select(
                    table.c.id, table.c[month_column], table.c.limit_amount
                ).order_by(table.c.id)
            )
            return [tuple(row) for row in rows]

    try:
        # Before the rename
        command.upgrade(cfg, "91550567d457")
        add_budget("month", date(2026, 3, 1), 250)

        command.upgrade(cfg, "head")
        upgraded = budgets("start_month")
        # The id sequence continues after the copied rows
        add_budget("start_month", date(2026, 4, 1), 300)
        command.downgrade(cfg, "91550567d457")
        downgraded = budgets("month")
    finally:
        engine.dispose()

    assert upgraded == [(1, date(2026, 3, 1), Decimal(250))]
    assert downgraded == [
        (1, date(2026, 3, 1), Decimal(250)),
        (2, date(2026, 4, 1), Decimal(300)),
    ]
