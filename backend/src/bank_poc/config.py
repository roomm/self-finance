from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    data_dir: str = "data"
    # Defaults to a SQLite file in DATA_DIR (dev). Staging/prod set a PostgreSQL URL.
    database_url: str = ""

    @model_validator(mode="after")
    def _default_database_url(self) -> Settings:
        if not self.database_url:
            db_file = Path(self.data_dir) / "finance.db"
            self.database_url = f"sqlite:///{db_file.as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
