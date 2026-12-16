from bank_poc.config import Settings


def test_database_url_defaults_to_sqlite_in_data_dir() -> None:
    settings = Settings(data_dir="some/dir", database_url="")

    assert settings.database_url == "sqlite:///some/dir/finance.db"


def test_explicit_database_url_is_kept() -> None:
    url = "postgresql+psycopg://user@db:5432/finance"

    assert Settings(database_url=url).database_url == url
