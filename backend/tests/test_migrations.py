from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, func, inspect, select

from bank_poc.infrastructure.persistence.models import Base, CategoryRuleModel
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
