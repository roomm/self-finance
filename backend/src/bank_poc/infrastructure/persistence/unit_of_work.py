from collections.abc import Callable
from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session

from bank_poc.infrastructure.persistence.mappers import EntityTracker
from bank_poc.infrastructure.persistence.repositories import (
    SqlAlchemyAccountRepository,
    SqlAlchemyAISettingsRepository,
    SqlAlchemyBankAuthRequestRepository,
    SqlAlchemyBankSessionRepository,
    SqlAlchemyBudgetRepository,
    SqlAlchemyCategoryRepository,
    SqlAlchemyCategoryRuleRepository,
    SqlAlchemyGoalRepository,
    SqlAlchemyInsightsRepository,
    SqlAlchemySyncRunRepository,
    SqlAlchemyTransactionCategoryRepository,
    SqlAlchemyTransactionRepository,
)

SessionFactory = Callable[[], Session]


class SqlAlchemyUnitOfWork:
    """A database session per `with` block; reusable for consecutive blocks.

    Repositories return plain domain entities; the block's `EntityTracker`
    writes their changes to the ORM models on every query and on `commit()`.
    """

    bank_sessions: SqlAlchemyBankSessionRepository
    auth_requests: SqlAlchemyBankAuthRequestRepository
    accounts: SqlAlchemyAccountRepository
    transactions: SqlAlchemyTransactionRepository
    sync_runs: SqlAlchemySyncRunRepository
    categories: SqlAlchemyCategoryRepository
    category_rules: SqlAlchemyCategoryRuleRepository
    transaction_categories: SqlAlchemyTransactionCategoryRepository
    budgets: SqlAlchemyBudgetRepository
    goals: SqlAlchemyGoalRepository
    ai_settings: SqlAlchemyAISettingsRepository
    insights: SqlAlchemyInsightsRepository

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory
        self._tracker: EntityTracker | None = None

    @property
    def tracker(self) -> EntityTracker:
        if self._tracker is None:
            raise RuntimeError("The unit of work is not active (use `with`)")
        return self._tracker

    @property
    def session(self) -> Session:
        return self.tracker.session

    def __enter__(self) -> Self:
        if self._tracker is not None:
            raise RuntimeError("The unit of work is already active")
        tracker = EntityTracker(self._session_factory())
        self._tracker = tracker
        self.bank_sessions = SqlAlchemyBankSessionRepository(tracker)
        self.auth_requests = SqlAlchemyBankAuthRequestRepository(tracker)
        self.accounts = SqlAlchemyAccountRepository(tracker)
        self.transactions = SqlAlchemyTransactionRepository(tracker)
        self.sync_runs = SqlAlchemySyncRunRepository(tracker)
        self.categories = SqlAlchemyCategoryRepository(tracker)
        self.category_rules = SqlAlchemyCategoryRuleRepository(tracker)
        self.transaction_categories = SqlAlchemyTransactionCategoryRepository(tracker)
        self.budgets = SqlAlchemyBudgetRepository(tracker)
        self.goals = SqlAlchemyGoalRepository(tracker)
        self.ai_settings = SqlAlchemyAISettingsRepository(tracker)
        self.insights = SqlAlchemyInsightsRepository(tracker)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # Uncommitted changes are discarded; entities keep their in-memory state
        self.session.close()
        self._tracker = None

    def commit(self) -> None:
        self.tracker.commit()

    def rollback(self) -> None:
        self.tracker.rollback()
