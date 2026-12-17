"""Repository interfaces: collection-like access to the domain entities."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple, Protocol

from bank_poc.domain.balances import BalanceEntry
from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    SyncRun,
    Transaction,
)
from bank_poc.domain.budgeting import Budget, Goal
from bank_poc.domain.categories import Category, CategoryRule, TransactionCategory
from bank_poc.domain.insights import SavedInsights
from bank_poc.domain.reports import LedgerEntry
from bank_poc.domain.settings import AISettings


@dataclass(frozen=True)
class TransactionQuery:
    """Filters to search transactions; all of them must match.

    Dates are the booking date (the value date while pending), inclusive.
    Amounts are signed (negative for debits), inclusive.
    """

    date_from: date | None = None
    date_to: date | None = None
    account_id: int | None = None
    # Transactions in any of these categories
    category_ids: frozenset[int] | None = None
    uncategorized: bool = False
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    # In the description or the counterparty, ignoring case (and accents)
    text: str | None = None


class TransactionText(NamedTuple):
    id: int
    description: str
    counterparty: str | None


class BankSessionRepository(Protocol):
    def add(self, bank_session: BankSession) -> None: ...

    def get_by_session_id(self, session_id: str) -> BankSession | None: ...

    def latest(self) -> BankSession | None:
        """The most recently created consent."""
        ...


class BankAuthRequestRepository(Protocol):
    def add(self, request: BankAuthRequest) -> None: ...

    def get_by_state(self, state: str) -> BankAuthRequest | None: ...

    def delete_created_before(self, cutoff: datetime) -> None: ...


class AccountRepository(Protocol):
    def add(self, account: Account) -> None: ...

    def get(self, account_id: int) -> Account | None: ...

    def get_by_uid(self, uid: str) -> Account | None: ...

    def get_by_identification_hash(
        self, identification_hash: str
    ) -> Account | None: ...

    def get_by_iban(self, iban: str) -> Account | None: ...

    def list_all(self) -> Sequence[Account]: ...

    def list_with_active_consent(self) -> Sequence[Account]:
        """Accounts whose consent is active (it may be past its validity date)."""
        ...

    def has_usable_consent(self, now: datetime) -> bool:
        """Some account has an active consent that has not expired yet."""
        ...


class TransactionRepository(Protocol):
    def add(self, transaction: Transaction) -> None: ...

    def delete(self, transaction: Transaction) -> None: ...

    def get(self, transaction_id: int) -> Transaction | None: ...

    def get_many(self, ids: Sequence[int]) -> dict[int, Transaction]: ...

    def list_uncategorized(
        self, *, ids: Sequence[int] | None = None, limit: int | None = None
    ) -> Sequence[Transaction]:
        """Transactions without a category (only `ids`, if given), newest first."""
        ...

    def find_by_dedup_hashes(self, hashes: Sequence[str]) -> dict[str, Transaction]: ...

    def latest_booked_date(self, account_id: int) -> date | None: ...

    def pending_for_account(
        self, account_id: int, *, since: date | None = None
    ) -> Sequence[Transaction]:
        """Pending transactions booked on/after `since` or without booking date."""
        ...

    def count_by_account(self) -> dict[int, int]: ...

    def search(
        self, query: TransactionQuery, *, limit: int | None, offset: int = 0
    ) -> Sequence[Transaction]:
        """Matching transactions, newest first."""
        ...

    def count(self, query: TransactionQuery) -> int: ...

    def ledger(
        self, date_from: date, date_to: date, *, account_id: int | None = None
    ) -> Sequence[LedgerEntry]:
        """Dated amounts and categories between two days (inclusive).

        Ignored accounts are left out unless asked for by `account_id`.
        """
        ...

    def balance_history(self) -> Sequence[BalanceEntry]:
        """All dated booked transactions of non-ignored accounts, in chronological
        order, including those after the requested balance period."""
        ...

    def list_texts(self) -> Sequence[TransactionText]:
        """Description and counterparty of every transaction, newest first."""
        ...


class CategoryRepository(Protocol):
    def add(self, category: Category) -> None: ...

    def delete(self, category: Category) -> None: ...

    def get(self, category_id: int) -> Category | None: ...

    def list_all(self) -> Sequence[Category]: ...


class CategoryRuleRepository(Protocol):
    def add(self, rule: CategoryRule) -> None: ...

    def delete(self, rule: CategoryRule) -> None: ...

    def get(self, rule_id: int) -> CategoryRule | None: ...

    def list_all(self) -> Sequence[CategoryRule]:
        """All the rules in evaluation order (priority, then oldest first)."""
        ...

    def list_by_category(self, category_id: int) -> Sequence[CategoryRule]: ...

    def list_active(self) -> Sequence[CategoryRule]: ...


class TransactionCategoryRepository(Protocol):
    def add(self, assignment: TransactionCategory) -> None: ...

    def get(self, transaction_id: int) -> TransactionCategory | None: ...

    def get_many(
        self, transaction_ids: Sequence[int]
    ) -> dict[int, TransactionCategory]: ...

    def list_by_category(self, category_id: int) -> Sequence[TransactionCategory]: ...

    def list_by_rule(self, rule_id: int) -> Sequence[TransactionCategory]: ...

    def list_unconfirmed_ai(self) -> Sequence[TransactionCategory]: ...

    def list_confirmed(self, limit: int) -> Sequence[TransactionCategory]:
        """Categories confirmed by the user, most recently changed first."""
        ...

    def pending_review(
        self, threshold: Decimal, *, limit: int, offset: int = 0
    ) -> Sequence[TransactionCategory]:
        """Unconfirmed AI suggestions below `threshold`, newest transactions first."""
        ...

    def count_pending_review(self, threshold: Decimal) -> int: ...


class SyncRunRepository(Protocol):
    def add(self, run: SyncRun) -> None: ...

    def latest_for_account(self, account_id: int) -> SyncRun | None: ...

    def list_recent(self, limit: int) -> Sequence[SyncRun]: ...

    def last_success_finished_at(self) -> datetime | None: ...


class BudgetRepository(Protocol):
    def add(self, budget: Budget) -> None: ...

    def delete(self, budget: Budget) -> None: ...

    def get(self, budget_id: int) -> Budget | None: ...

    def list_all(self) -> Sequence[Budget]:
        """By category, then start month."""
        ...


class GoalRepository(Protocol):
    def add(self, goal: Goal) -> None: ...

    def delete(self, goal: Goal) -> None: ...

    def get(self, goal_id: int) -> Goal | None: ...

    def list_all(self) -> Sequence[Goal]: ...


class InsightsRepository(Protocol):
    def get(self, month: date) -> SavedInsights | None: ...

    def save(self, insights: SavedInsights) -> None: ...


class AISettingsRepository(Protocol):
    """The single row of AI settings chosen in the app."""

    def get(self) -> AISettings | None: ...

    def add(self, settings: AISettings) -> None: ...
