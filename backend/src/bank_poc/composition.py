"""Builds the use cases shared by the API, the scheduler and the CLI."""

import logging
from datetime import date, datetime
from threading import Lock
from typing import Any
from zoneinfo import ZoneInfo

from bank_poc.application.clock import Today
from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.classifier import TransactionClassifier
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.use_cases.ai_settings import load_ai_settings
from bank_poc.application.use_cases.categorize_transactions import (
    CategorizeTransactions,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.config import Settings
from bank_poc.domain.settings import AISettings
from bank_poc.infrastructure.ai.classifier import LLMTransactionClassifier
from bank_poc.infrastructure.ai.providers import LLMError, create_llm_provider

logger = logging.getLogger(__name__)


def apply_ai_settings(settings: Settings, overrides: AISettings) -> Settings:
    """The settings with the AI values chosen in the app."""
    update: dict[str, Any] = {
        name: value
        for name, value in (
            ("llm_provider", overrides.llm_provider),
            ("openrouter_model", overrides.openrouter_model),
            ("llamacpp_model", overrides.llamacpp_model),
            ("ai_confidence_threshold", overrides.confidence_threshold),
        )
        if value is not None
    }
    return settings.model_copy(update=update) if update else settings


def load_effective_settings(uow: UnitOfWork, settings: Settings) -> Settings:
    with uow:
        return apply_ai_settings(settings, load_ai_settings(uow))


def local_today(settings: Settings) -> Today:
    timezone = ZoneInfo(settings.app_timezone)

    def today() -> date:
        return datetime.now(timezone).date()

    return today


def create_classifier(settings: Settings) -> LLMTransactionClassifier | None:
    """The configured AI classifier; None when disabled or misconfigured."""
    try:
        provider = create_llm_provider(settings)
    except LLMError as exc:
        logger.warning("AI categorization disabled: %s", exc)
        return None
    return LLMTransactionClassifier(provider) if provider is not None else None


class ClassifierCache:
    """One classifier for the current AI settings; a new one when they change.

    Replaced classifiers are not closed: a background sync may still use them.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._key: tuple[str, str, str] | None = None
        self._classifier: LLMTransactionClassifier | None = None

    def get(self, settings: Settings) -> LLMTransactionClassifier | None:
        key = (
            settings.llm_provider,
            settings.openrouter_model,
            settings.llamacpp_model,
        )
        with self._lock:
            if key != self._key:
                self._classifier = create_classifier(settings)
                self._key = key
            return self._classifier


def build_categorizer(
    uow: UnitOfWork,
    settings: Settings,
    classifier: TransactionClassifier | None,
) -> CategorizeTransactions:
    return CategorizeTransactions(
        uow,
        classifier,
        confidence_threshold=settings.ai_confidence_threshold,
        batch_size=settings.ai_batch_size,
        example_count=settings.ai_example_count,
        redact_terms=settings.redact_terms,
    )


def build_sync(
    uow: UnitOfWork,
    gateway: BankGateway,
    settings: Settings,
    classifier: TransactionClassifier | None,
) -> SyncAccounts:
    """Synchronization followed by the categorization of the new transactions."""
    return SyncAccounts(
        uow,
        gateway,
        overlap_days=settings.sync_overlap_days,
        categorizer=build_categorizer(uow, settings, classifier),
    )
