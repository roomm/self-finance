"""Unit of Work: one business transaction over the repositories."""

from types import TracebackType
from typing import Protocol, Self

from bank_poc.application.ports.repositories import (
    AccountRepository,
    AISettingsRepository,
    BankAuthRequestRepository,
    BankSessionRepository,
    BudgetRepository,
    CategoryRepository,
    CategoryRuleRepository,
    GoalRepository,
    InsightsRepository,
    SyncRunRepository,
    TransactionCategoryRepository,
    TransactionRepository,
)


class UnitOfWork(Protocol):
    """Use as a context manager; changes are only persisted on `commit()`.

    Leaving the block without committing discards pending changes. Entities
    keep their data after the block, but changes made to them afterwards are
    not tracked: load them again in a new block to modify them.
    """

    @property
    def bank_sessions(self) -> BankSessionRepository: ...

    @property
    def auth_requests(self) -> BankAuthRequestRepository: ...

    @property
    def accounts(self) -> AccountRepository: ...

    @property
    def transactions(self) -> TransactionRepository: ...

    @property
    def sync_runs(self) -> SyncRunRepository: ...

    @property
    def categories(self) -> CategoryRepository: ...

    @property
    def category_rules(self) -> CategoryRuleRepository: ...

    @property
    def transaction_categories(self) -> TransactionCategoryRepository: ...

    @property
    def budgets(self) -> BudgetRepository: ...

    @property
    def goals(self) -> GoalRepository: ...

    @property
    def ai_settings(self) -> AISettingsRepository: ...

    @property
    def insights(self) -> InsightsRepository: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None:
        """Discard uncommitted changes; loaded entities get their stored state back.

        Entities added since the last commit are forgotten.
        """
        ...
