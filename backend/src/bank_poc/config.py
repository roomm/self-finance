from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    data_dir: str = "data"
    # Defaults to a SQLite file in DATA_DIR (dev). Staging/prod set a PostgreSQL URL.
    database_url: str = ""

    # Enable Banking (PSD2)
    enable_banking_app_id: str = ""
    # Path to the application's private RSA key (.pem)
    enable_banking_key: str = ""
    enable_banking_base_url: str = "https://api.enablebanking.com"
    enable_banking_redirect_url: str = "http://localhost:8000/api/bank/callback"
    # Where the browser is sent after the bank authorization finishes
    frontend_url: str = "http://localhost:5173"

    # Synchronization
    # Re-fetch this many days before the last booked transaction (late bookings)
    sync_overlap_days: int = 7
    sync_cron: str = "0 7 * * *"
    scheduler_enabled: bool = True
    app_timezone: str = "Europe/Madrid"
    consent_warning_days: int = 14

    @model_validator(mode="after")
    def _default_database_url(self) -> Settings:
        if not self.database_url:
            db_file = Path(self.data_dir) / "finance.db"
            self.database_url = f"sqlite:///{db_file.as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
