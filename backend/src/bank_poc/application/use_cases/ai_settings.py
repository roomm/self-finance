"""AI settings chosen in the app (they override the environment)."""

from dataclasses import dataclass
from decimal import Decimal

from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.settings import AIProvider, AISettings


@dataclass(frozen=True)
class AISettingsInput:
    """None keeps the value from the environment."""

    llm_provider: AIProvider | None = None
    openrouter_model: str | None = None
    llamacpp_model: str | None = None
    confidence_threshold: Decimal | None = None


def load_ai_settings(uow: UnitOfWork) -> AISettings:
    """The stored settings; empty (all from the environment) if never saved."""
    return uow.ai_settings.get() or AISettings()


class GetAISettings:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self) -> AISettings:
        with self._uow as uow:
            return load_ai_settings(uow)


class UpdateAISettings:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, data: AISettingsInput) -> AISettings:
        with self._uow as uow:
            stored = uow.ai_settings.get()
            settings = stored or AISettings()
            settings.update(
                llm_provider=data.llm_provider,
                openrouter_model=data.openrouter_model,
                llamacpp_model=data.llamacpp_model,
                confidence_threshold=data.confidence_threshold,
            )
            if stored is None:
                uow.ai_settings.add(settings)
            uow.commit()
            return settings
