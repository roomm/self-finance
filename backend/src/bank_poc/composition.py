"""Builds the use cases shared by the API, the scheduler and the CLI."""

import logging

from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.classifier import TransactionClassifier
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.use_cases.categorize_transactions import (
    CategorizeTransactions,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.config import Settings
from bank_poc.infrastructure.ai.classifier import LLMTransactionClassifier
from bank_poc.infrastructure.ai.providers import LLMError, create_llm_provider

logger = logging.getLogger(__name__)


def create_classifier(settings: Settings) -> LLMTransactionClassifier | None:
    """The configured AI classifier; None when disabled or misconfigured."""
    try:
        provider = create_llm_provider(settings)
    except LLMError as exc:
        logger.warning("AI categorization disabled: %s", exc)
        return None
    return LLMTransactionClassifier(provider) if provider is not None else None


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
