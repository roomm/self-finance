import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, exists, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

# Never start the background sync scheduler from tests
os.environ["SCHEDULER_ENABLED"] = "false"
# Nor call a real model configured in a developer's .env
os.environ["LLM_PROVIDER"] = "none"

from bank_poc.infrastructure.persistence.database import (  # noqa: E402
    create_db_engine,
)
from bank_poc.infrastructure.persistence.models import Base  # noqa: E402

pytest_plugins = ["tests.fake_bank"]

BACKEND_DIR = Path(__file__).resolve().parents[1]
POSTGRES_IMAGE = "postgres:19-alpine"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--postgres",
        action="store_true",
        help="Run database tests against PostgreSQL (testcontainers) instead of SQLite",
    )


def alembic_config(url: str) -> Config:
    cfg = Config(BACKEND_DIR / "alembic.ini", toml_file=BACKEND_DIR / "pyproject.toml")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture(scope="session")
def use_postgres(request: pytest.FixtureRequest) -> bool:
    return bool(request.config.getoption("--postgres"))


@pytest.fixture(scope="session")
def database_url(
    use_postgres: bool, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    if not use_postgres:
        yield sqlite_url(tmp_path_factory.mktemp("db") / "test.db")
        return

    try:
        from testcontainers.community.postgres import PostgresContainer

        container = PostgresContainer(POSTGRES_IMAGE, driver="psycopg")
        container.start()
    except Exception as exc:  # Docker not available
        pytest.fail(f"PostgreSQL test container unavailable: {exc}")
    try:
        yield container.get_connection_url()
    finally:
        container.stop()


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    command.upgrade(alembic_config(database_url), "head")
    engine = create_db_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    """Session whose changes are rolled back after each test."""
    with engine.connect() as conn:
        trans = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            trans.rollback()


@pytest.fixture
def session_factory(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Real (committing) sessions, for code that opens its own sessions.

    Data is deleted after the test; the seeded categories and rules are kept.
    """
    seeded = {"categories", "category_rules"}
    tables = Base.metadata.tables
    with engine.connect() as conn:
        max_ids = {
            name: conn.scalar(select(func.max(tables[name].c.id))) or 0
            for name in seeded
        }
    yield sessionmaker(bind=engine, expire_on_commit=False)
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            if table.name == "categories":
                _delete_new_categories(conn, max_ids[table.name])
            elif table.name in seeded:
                conn.execute(table.delete().where(table.c.id > max_ids[table.name]))
            else:
                conn.execute(table.delete())


def _delete_new_categories(conn: Connection, max_id: int) -> None:
    """Subcategories first: the parent foreign key is RESTRICT."""
    categories = Base.metadata.tables["categories"]
    children = categories.alias("children")
    while True:
        leaves = categories.delete().where(
            categories.c.id > max_id,
            ~exists().where(children.c.parent_id == categories.c.id),
        )
        if not conn.execute(leaves).rowcount:
            return


@pytest.fixture
def empty_database_url(
    database_url: str, use_postgres: bool, tmp_path: Path
) -> Iterator[str]:
    """A fresh, empty database (for migration tests)."""
    if not use_postgres:
        yield sqlite_url(tmp_path / "migration_check.db")
        return

    name = "migration_check"
    admin = create_engine(database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name}"))
        conn.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield (
            make_url(database_url)
            .set(database=name)
            .render_as_string(hide_password=False)
        )
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        admin.dispose()
