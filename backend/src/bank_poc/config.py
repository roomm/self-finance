from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://finance:finance@localhost:5432/finance"
    data_dir: str = "data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
