from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from bank_poc.domain.settings import AIProvider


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

    # AI categorization ("none" = rules and manual review only)
    llm_provider: AIProvider = AIProvider.NONE
    # Suggestions below this confidence are queued for manual review
    ai_confidence_threshold: Annotated[Decimal, Field(ge=0, le=1)] = Decimal("0.8")
    # Transactions per request to the model
    ai_batch_size: Annotated[int, Field(ge=1, le=100)] = 20
    # Confirmed transactions sent as examples in each request
    ai_example_count: Annotated[int, Field(ge=0, le=100)] = 20
    # Comma-separated words masked before sending descriptions (e.g. your name)
    ai_redact_terms: str = ""
    llm_timeout_seconds: Annotated[float, Field(gt=0)] = 120.0
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Docker: http://llamacpp:8080/v1 (the `local-llm` profile)
    llamacpp_base_url: str = "http://localhost:8081/v1"
    llamacpp_model: str = "local-model"

    @property
    def redact_terms(self) -> list[str]:
        return [
            term.strip() for term in self.ai_redact_terms.split(",") if term.strip()
        ]

    @model_validator(mode="after")
    def _default_database_url(self) -> Settings:
        if not self.database_url:
            db_file = Path(self.data_dir) / "finance.db"
            self.database_url = f"sqlite:///{db_file.as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
