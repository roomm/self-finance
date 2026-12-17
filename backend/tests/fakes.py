"""In-memory adapters for testing the use cases without database or bank."""

import dataclasses
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count
from types import TracebackType
from typing import Any, Self

from bank_poc.application.ports.bank_gateway import (
    AuthorizedAccount,
    AuthorizedSession,
    BankGatewayError,
    BankInfo,
)
from bank_poc.application.ports.classifier import (
    CategoryOption,
    ClassificationExample,
    ClassificationItem,
    ClassifierError,
    Suggestion,
)
from bank_poc.application.ports.repositories import TransactionQuery, TransactionText
from bank_poc.domain.balances import BalanceEntry
from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    BankSessionStatus,
    BankTransactionRecord,
    SyncRun,
    SyncStatus,
    Transaction,
    TransactionStatus,
)
from bank_poc.domain.budgeting import Budget, Goal
from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    CategorySource,
    TransactionCategory,
    strip_accents,
)
from bank_poc.domain.insights import SavedInsights
from bank_poc.domain.reports import LedgerEntry
from bank_poc.domain.settings import AISettings

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


class Store:
    """Entities by type, with commit/rollback snapshots (like a database)."""

    def __init__(self) -> None:
        self.objects: dict[type, list[Any]] = {}
        self._ids = count(1)
        self._snapshots: dict[int, dict[str, Any]] = {}
        self._added: list[Any] = []
        self._deleted: list[Any] = []

    def all(self, kind: type) -> list[Any]:
        return self.objects.setdefault(kind, [])

    def add(self, obj: Any) -> None:
        if obj in self.all(type(obj)):
            return
        has_id = any(f.name == "id" for f in dataclasses.fields(obj))
        if has_id and getattr(obj, "id", None) is None:
            obj.id = next(self._ids)
        self.all(type(obj)).append(obj)
        self._added.append(obj)

    def delete(self, obj: Any) -> None:
        self.all(type(obj)).remove(obj)
        self._deleted.append(obj)

    def commit(self) -> None:
        self._added.clear()
        self._deleted.clear()
        self._snapshots = {
            id(obj): dict(vars(obj)) for objs in self.objects.values() for obj in objs
        }

    def rollback(self) -> None:
        for obj in self._added:
            self.all(type(obj)).remove(obj)
        for obj in self._deleted:
            self.all(type(obj)).append(obj)
        self._added.clear()
        self._deleted.clear()
        for objs in self.objects.values():
            for obj in objs:
                vars(obj).update(self._snapshots.get(id(obj), {}))


class InMemoryBankSessionRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def _all(self) -> list[BankSession]:
        return self._store.all(BankSession)

    def add(self, bank_session: BankSession) -> None:
        self._store.add(bank_session)

    def get_by_session_id(self, session_id: str) -> BankSession | None:
        return next((s for s in self._all() if s.session_id == session_id), None)

    def latest(self) -> BankSession | None:
        return max(self._all(), key=lambda s: s.id, default=None)


class InMemoryBankAuthRequestRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, request: BankAuthRequest) -> None:
        self._store.add(request)

    def get_by_state(self, state: str) -> BankAuthRequest | None:
        requests: list[BankAuthRequest] = self._store.all(BankAuthRequest)
        return next((r for r in requests if r.state == state), None)

    def delete_created_before(self, cutoff: datetime) -> None:
        for request in list(self._store.all(BankAuthRequest)):
            if request.created_at < cutoff:
                self._store.delete(request)


class InMemoryAccountRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def _all(self) -> list[Account]:
        return sorted(self._store.all(Account), key=lambda a: a.id)

    def add(self, account: Account) -> None:
        if account.bank_session is not None:
            self._store.add(account.bank_session)
        self._store.add(account)

    def get(self, account_id: int) -> Account | None:
        return next((a for a in self._all() if a.id == account_id), None)

    def get_by_uid(self, uid: str) -> Account | None:
        return next((a for a in self._all() if a.uid == uid), None)

    def get_by_identification_hash(self, identification_hash: str) -> Account | None:
        return next(
            (a for a in self._all() if a.identification_hash == identification_hash),
            None,
        )

    def get_by_iban(self, iban: str) -> Account | None:
        return next((a for a in self._all() if a.iban == iban), None)

    def list_all(self) -> Sequence[Account]:
        return self._all()

    def list_with_active_consent(self) -> Sequence[Account]:
        return [
            a
            for a in self._all()
            if a.bank_session and a.bank_session.status == BankSessionStatus.ACTIVE
        ]

    def has_usable_consent(self, now: datetime) -> bool:
        return any(
            a.bank_session and a.bank_session.is_usable(now) for a in self._all()
        )


class InMemoryTransactionRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def _all(self) -> list[Transaction]:
        return self._store.all(Transaction)

    def add(self, transaction: Transaction) -> None:
        self._store.add(transaction)

    def delete(self, transaction: Transaction) -> None:
        self._store.delete(transaction)

    def get(self, transaction_id: int) -> Transaction | None:
        return next((t for t in self._all() if t.id == transaction_id), None)

    def get_many(self, ids: Sequence[int]) -> dict[int, Transaction]:
        wanted = set(ids)
        return {t.id: t for t in self._all() if t.id in wanted}

    def list_uncategorized(
        self, *, ids: Sequence[int] | None = None, limit: int | None = None
    ) -> Sequence[Transaction]:
        categorized = {a.transaction_id for a in self._store.all(TransactionCategory)}
        wanted = None if ids is None else set(ids)
        found = sorted(
            (
                t
                for t in self._all()
                if t.id not in categorized and (wanted is None or t.id in wanted)
            ),
            key=_newest_first_key,
            reverse=True,
        )
        return found[:limit]

    def find_by_dedup_hashes(self, hashes: Sequence[str]) -> dict[str, Transaction]:
        wanted = set(hashes)
        return {t.dedup_hash: t for t in self._all() if t.dedup_hash in wanted}

    def latest_booked_date(self, account_id: int) -> date | None:
        dates = [
            t.booking_date
            for t in self._all()
            if t.account_id == account_id
            and t.status == TransactionStatus.BOOKED
            and t.booking_date is not None
        ]
        return max(dates, default=None)

    def pending_for_account(
        self, account_id: int, *, since: date | None = None
    ) -> Sequence[Transaction]:
        return [
            t
            for t in self._all()
            if t.account_id == account_id
            and t.status == TransactionStatus.PENDING
            and (since is None or t.booking_date is None or t.booking_date >= since)
        ]

    def count_by_account(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        for t in self._all():
            counts[t.account_id] = counts.get(t.account_id, 0) + 1
        return counts

    def _category_ids(self) -> dict[int, int]:
        return {
            a.transaction_id: a.category_id
            for a in self._store.all(TransactionCategory)
        }

    def _matching(self, query: TransactionQuery) -> list[Transaction]:
        categories = self._category_ids()
        found = [t for t in self._all() if _matches(t, categories.get(t.id), query)]
        return sorted(found, key=_newest_first_key, reverse=True)

    def search(
        self, query: TransactionQuery, *, limit: int | None, offset: int = 0
    ) -> Sequence[Transaction]:
        found = self._matching(query)[offset:]
        return found if limit is None else found[:limit]

    def count(self, query: TransactionQuery) -> int:
        return len(self._matching(query))

    def _ignored_account_ids(self) -> set[int]:
        return {a.id for a in self._store.all(Account) if a.ignored}

    def ledger(
        self, date_from: date, date_to: date, *, account_id: int | None = None
    ) -> Sequence[LedgerEntry]:
        categories = self._category_ids()
        ignored = self._ignored_account_ids()
        return [
            LedgerEntry(day, t.amount, categories.get(t.id))
            for t in self._all()
            if (day := _transaction_day(t)) is not None
            and date_from <= day <= date_to
            and (
                t.account_id == account_id
                if account_id is not None
                else t.account_id not in ignored
            )
        ]

    def balance_history(self) -> Sequence[BalanceEntry]:
        ignored = self._ignored_account_ids()
        booked = [
            t
            for t in self._all()
            if t.status == TransactionStatus.BOOKED
            and t.account_id not in ignored
            and _transaction_day(t) is not None
        ]
        return [
            BalanceEntry(t.account_id, day, t.amount, t.balance_after)
            for t in sorted(booked, key=_chronological_key)
            if (day := _transaction_day(t)) is not None
        ]

    def list_texts(self) -> Sequence[TransactionText]:
        return [
            TransactionText(t.id, t.description, t.counterparty)
            for t in sorted(self._all(), key=_newest_first_key, reverse=True)
        ]


def _transaction_day(transaction: Transaction) -> date | None:
    return transaction.booking_date or transaction.value_date


def _chronological_key(transaction: Transaction) -> tuple[date, str, int]:
    # Python equivalent of CHRONOLOGICAL
    return (
        _transaction_day(transaction) or date.min,
        transaction.entry_reference or "",
        -transaction.id,
    )


def _matches(
    transaction: Transaction, category_id: int | None, query: TransactionQuery
) -> bool:
    day = _transaction_day(transaction)
    if query.date_from is not None and (day is None or day < query.date_from):
        return False
    if query.date_to is not None and (day is None or day > query.date_to):
        return False
    if query.account_id is not None and transaction.account_id != query.account_id:
        return False
    if query.category_ids is not None and category_id not in query.category_ids:
        return False
    if query.uncategorized and category_id is not None:
        return False
    if query.min_amount is not None and transaction.amount < query.min_amount:
        return False
    if query.max_amount is not None and transaction.amount > query.max_amount:
        return False
    if query.text:
        needles = {query.text.casefold(), strip_accents(query.text).casefold()}
        values = [transaction.description, transaction.counterparty or ""]
        if not any(n in v.casefold() for n in needles for v in values):
            return False
    return True


def _newest_first_key(transaction: Transaction) -> tuple[bool, date, int]:
    booking_date = transaction.booking_date
    return (booking_date is None, booking_date or date.min, transaction.id)


class InMemoryCategoryRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, category: Category) -> None:
        if category.parent is not None:
            self._store.add(category.parent)
        self._store.add(category)

    def delete(self, category: Category) -> None:
        assert not any(c.parent is category for c in self._store.all(Category)), (
            "category with subcategories"
        )
        self._store.delete(category)
        # ON DELETE CASCADE
        for kind in (CategoryRule, TransactionCategory, Budget):
            for obj in list(self._store.all(kind)):
                if obj.category_id == category.id:
                    self._store.delete(obj)

    def get(self, category_id: int) -> Category | None:
        categories: list[Category] = self._store.all(Category)
        return next((c for c in categories if c.id == category_id), None)

    def list_all(self) -> Sequence[Category]:
        return sorted(self._store.all(Category), key=lambda c: c.id)


class InMemoryCategoryRuleRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, rule: CategoryRule) -> None:
        self._store.add(rule)

    def delete(self, rule: CategoryRule) -> None:
        self._store.delete(rule)
        # ON DELETE SET NULL
        for assignment in self._store.all(TransactionCategory):
            if assignment.rule is rule:
                assignment.rule = None

    def get(self, rule_id: int) -> CategoryRule | None:
        return next((r for r in self.list_all() if r.id == rule_id), None)

    def list_all(self) -> Sequence[CategoryRule]:
        rules: list[CategoryRule] = self._store.all(CategoryRule)
        return sorted(rules, key=lambda r: (r.priority, r.id))

    def list_by_category(self, category_id: int) -> Sequence[CategoryRule]:
        return [r for r in self.list_all() if r.category_id == category_id]

    def list_active(self) -> Sequence[CategoryRule]:
        return [r for r in self.list_all() if r.is_active]


class InMemoryTransactionCategoryRepository:
    def __init__(self, store: Store) -> None:
        self._store = store
        # Insertion/update order stands in for `updated_at`
        self._changes = count()
        self._changed: dict[int, int] = {}

    def _all(self) -> list[TransactionCategory]:
        return self._store.all(TransactionCategory)

    def add(self, assignment: TransactionCategory) -> None:
        if assignment.rule is not None:
            self._store.add(assignment.rule)
        self._store.add(assignment)
        self.touch(assignment)

    def touch(self, assignment: TransactionCategory) -> None:
        self._changed[assignment.transaction_id] = next(self._changes)

    def get(self, transaction_id: int) -> TransactionCategory | None:
        return next(
            (a for a in self._all() if a.transaction_id == transaction_id), None
        )

    def get_many(
        self, transaction_ids: Sequence[int]
    ) -> dict[int, TransactionCategory]:
        wanted = set(transaction_ids)
        return {a.transaction_id: a for a in self._all() if a.transaction_id in wanted}

    def list_by_category(self, category_id: int) -> Sequence[TransactionCategory]:
        return [a for a in self._all() if a.category_id == category_id]

    def list_by_rule(self, rule_id: int) -> Sequence[TransactionCategory]:
        return [a for a in self._all() if a.rule is not None and a.rule.id == rule_id]

    def list_unconfirmed_ai(self) -> Sequence[TransactionCategory]:
        return [
            a for a in self._all() if a.source == CategorySource.AI and not a.confirmed
        ]

    def list_confirmed(self, limit: int) -> Sequence[TransactionCategory]:
        confirmed = [a for a in self._all() if a.confirmed]
        confirmed.sort(
            key=lambda a: (self._changed.get(a.transaction_id, -1), a.transaction_id),
            reverse=True,
        )
        return confirmed[:limit]

    def _pending(self, threshold: Decimal) -> list[TransactionCategory]:
        return [a for a in self._all() if a.needs_review(threshold)]

    def pending_review(
        self, threshold: Decimal, *, limit: int, offset: int = 0
    ) -> Sequence[TransactionCategory]:
        transactions = {t.id: t for t in self._store.all(Transaction)}
        pending = sorted(
            self._pending(threshold),
            key=lambda a: _newest_first_key(transactions[a.transaction_id]),
            reverse=True,
        )
        return pending[offset : offset + limit]

    def count_pending_review(self, threshold: Decimal) -> int:
        return len(self._pending(threshold))


class InMemorySyncRunRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def _recent_first(self) -> list[SyncRun]:
        runs: list[SyncRun] = self._store.all(SyncRun)
        return sorted(runs, key=lambda r: (r.started_at, r.id), reverse=True)

    def add(self, run: SyncRun) -> None:
        self._store.add(run)

    def latest_for_account(self, account_id: int) -> SyncRun | None:
        return next(
            (r for r in self._recent_first() if r.account_id == account_id), None
        )

    def list_recent(self, limit: int) -> Sequence[SyncRun]:
        return self._recent_first()[:limit]

    def last_success_finished_at(self) -> datetime | None:
        return max(
            (
                r.finished_at
                for r in self._recent_first()
                if r.status == SyncStatus.SUCCESS and r.finished_at is not None
            ),
            default=None,
        )


class InMemoryBudgetRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, budget: Budget) -> None:
        self._store.add(budget)

    def delete(self, budget: Budget) -> None:
        self._store.delete(budget)

    def get(self, budget_id: int) -> Budget | None:
        return next((b for b in self.list_all() if b.id == budget_id), None)

    def list_all(self) -> Sequence[Budget]:
        budgets: list[Budget] = self._store.all(Budget)
        return sorted(budgets, key=lambda b: (b.category_id, b.start_month))


class InMemoryGoalRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, goal: Goal) -> None:
        self._store.add(goal)

    def delete(self, goal: Goal) -> None:
        self._store.delete(goal)

    def get(self, goal_id: int) -> Goal | None:
        return next((g for g in self.list_all() if g.id == goal_id), None)

    def list_all(self) -> Sequence[Goal]:
        goals: list[Goal] = self._store.all(Goal)
        return sorted(goals, key=lambda g: g.id)


class InMemoryAISettingsRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def get(self) -> AISettings | None:
        found: list[AISettings] = self._store.all(AISettings)
        return found[0] if found else None

    def add(self, settings: AISettings) -> None:
        assert self.get() in (None, settings), "only one row of AI settings"
        self._store.add(settings)


class InMemoryInsightsRepository:
    def __init__(self, store: Store) -> None:
        self._store = store

    def get(self, month: date) -> SavedInsights | None:
        items: list[SavedInsights] = self._store.all(SavedInsights)
        return next((item for item in items if item.month == month), None)

    def save(self, insights: SavedInsights) -> None:
        previous = self.get(insights.month)
        if previous is not None:
            self._store.delete(previous)
        self._store.add(insights)


class InMemoryUnitOfWork:
    def __init__(self) -> None:
        self.store = Store()
        self.commits = 0
        self.active = False
        self._bank_sessions = InMemoryBankSessionRepository(self.store)
        self._auth_requests = InMemoryBankAuthRequestRepository(self.store)
        self._accounts = InMemoryAccountRepository(self.store)
        self._transactions = InMemoryTransactionRepository(self.store)
        self._sync_runs = InMemorySyncRunRepository(self.store)
        self._categories = InMemoryCategoryRepository(self.store)
        self._category_rules = InMemoryCategoryRuleRepository(self.store)
        self._transaction_categories = InMemoryTransactionCategoryRepository(self.store)
        self._budgets = InMemoryBudgetRepository(self.store)
        self._goals = InMemoryGoalRepository(self.store)
        self._ai_settings = InMemoryAISettingsRepository(self.store)
        self._insights = InMemoryInsightsRepository(self.store)

    @property
    def bank_sessions(self) -> InMemoryBankSessionRepository:
        return self._bank_sessions

    @property
    def auth_requests(self) -> InMemoryBankAuthRequestRepository:
        return self._auth_requests

    @property
    def accounts(self) -> InMemoryAccountRepository:
        return self._accounts

    @property
    def transactions(self) -> InMemoryTransactionRepository:
        return self._transactions

    @property
    def sync_runs(self) -> InMemorySyncRunRepository:
        return self._sync_runs

    @property
    def categories(self) -> InMemoryCategoryRepository:
        return self._categories

    @property
    def category_rules(self) -> InMemoryCategoryRuleRepository:
        return self._category_rules

    @property
    def transaction_categories(self) -> InMemoryTransactionCategoryRepository:
        return self._transaction_categories

    @property
    def budgets(self) -> InMemoryBudgetRepository:
        return self._budgets

    @property
    def goals(self) -> InMemoryGoalRepository:
        return self._goals

    @property
    def ai_settings(self) -> InMemoryAISettingsRepository:
        return self._ai_settings

    @property
    def insights(self) -> InMemoryInsightsRepository:
        return self._insights

    def __enter__(self) -> Self:
        assert not self.active, "unit of work already active"
        self.active = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # Uncommitted changes are discarded, as when a database session closes
        self.store.rollback()
        self.active = False

    def commit(self) -> None:
        assert self.active, "commit outside of the unit of work"
        self.store.commit()
        self.commits += 1

    def rollback(self) -> None:
        self.store.rollback()

    def add_account(
        self,
        *,
        uid: str = "uid-main",
        identification_hash: str = "hash-main",
        iban: str | None = "ES9100810000000000001234",
        valid_until: datetime | None = None,
        status: BankSessionStatus = BankSessionStatus.ACTIVE,
    ) -> Account:
        """Seed a committed account with its consent."""
        bank_session = BankSession(
            session_id=f"session-{uid}",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=valid_until or NOW + timedelta(days=60),
            status=status,
        )
        account = Account(
            identification_hash=identification_hash,
            uid=uid,
            currency="EUR",
            bank_session=bank_session,
            iban=iban,
        )
        self.accounts.add(account)
        self.store.commit()
        return account

    def add_category(
        self,
        name: str,
        *,
        parent: Category | None = None,
        kind: CategoryKind = CategoryKind.EXPENSE,
    ) -> Category:
        """Seed a committed category."""
        category = Category(name=name, kind=kind, parent=parent)
        self.categories.add(category)
        self.store.commit()
        return category

    def add_rule(self, category: Category, pattern: str, **kwargs: Any) -> CategoryRule:
        """Seed a committed rule."""
        rule = CategoryRule.create(category_id=category.id, pattern=pattern, **kwargs)
        self.category_rules.add(rule)
        self.store.commit()
        return rule

    def add_transaction(
        self,
        account: Account,
        description: str,
        amount: str = "-10.00",
        *,
        booking_date: date | None = date(2026, 12, 1),
        counterparty: str | None = None,
        ref: str | None = None,
        balance_after: str | None = None,
    ) -> Transaction:
        """Seed a committed transaction."""
        record = make_record(
            ref,
            amount,
            booking_date=booking_date,
            description=description,
            counterparty=counterparty,
            balance_after=balance_after,
        )
        transaction = Transaction.from_record(
            account.id, f"hash-{next(self.store._ids)}", record
        )
        self.transactions.add(transaction)
        self.store.commit()
        return transaction


@dataclass
class FakeClassifier:
    """Answers from `answers` (description -> (category id, confidence))."""

    answers: dict[str, tuple[int, str]] = field(default_factory=dict)
    # Raised on the call with this (0-based) index
    fail_on_call: int | None = None
    # Extra suggestions appended to each answer (e.g. invalid refs)
    extra: list[Suggestion] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def classify(
        self,
        items: Sequence[ClassificationItem],
        *,
        categories: Sequence[CategoryOption],
        examples: Sequence[ClassificationExample] = (),
    ) -> list[Suggestion]:
        self.calls.append(
            {
                "items": list(items),
                "categories": list(categories),
                "examples": list(examples),
            }
        )
        if self.fail_on_call == len(self.calls) - 1:
            raise ClassifierError("model unavailable")
        suggestions = [
            Suggestion(item.ref, answer[0], Decimal(answer[1]))
            for item in items
            if (answer := self.answers.get(item.description)) is not None
        ]
        return suggestions + self.extra


class FakeGatewayError(BankGatewayError):
    def __init__(
        self, message: str, *, consent_lost: bool = False, revoked: bool = False
    ) -> None:
        super().__init__(message)
        self._consent_lost = consent_lost
        self._revoked = revoked

    @property
    def consent_lost(self) -> bool:
        return self._consent_lost

    @property
    def consent_revoked(self) -> bool:
        return self._revoked


@dataclass
class FakeGateway:
    banks: list[BankInfo] = field(
        default_factory=lambda: [BankInfo("Banco Sabadell", "ES", 15552000)]
    )
    # Per account uid: records to yield; an exception is raised when reached
    transactions: dict[str, list[BankTransactionRecord | Exception]] = field(
        default_factory=dict
    )
    session: AuthorizedSession | None = None
    error: Exception | None = None
    transaction_calls: list[tuple[str, date | None]] = field(default_factory=list)
    authorizations: list[dict[str, Any]] = field(default_factory=list)

    def _raise_error(self) -> None:
        if self.error is not None:
            raise self.error

    def list_banks(self, country: str) -> list[BankInfo]:
        self._raise_error()
        return [bank for bank in self.banks if bank.country == country]

    def start_authorization(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        state: str,
        redirect_url: str,
    ) -> str:
        self._raise_error()
        self.authorizations.append(
            {
                "aspsp_name": aspsp_name,
                "aspsp_country": aspsp_country,
                "valid_until": valid_until,
                "state": state,
                "redirect_url": redirect_url,
            }
        )
        return f"https://bank.test/authorize?state={state}"

    def create_session(self, code: str) -> AuthorizedSession:
        self._raise_error()
        assert self.session is not None, "no session configured"
        return self.session

    def iter_transactions(
        self, account_uid: str, *, date_from: date | None = None
    ) -> Iterator[BankTransactionRecord]:
        self.transaction_calls.append((account_uid, date_from))
        self._raise_error()
        for item in self.transactions.get(account_uid, []):
            if isinstance(item, Exception):
                raise item
            yield item


def make_record(
    ref: str | None,
    amount: str,
    *,
    status: str = "BOOK",
    booking_date: date | None = date(2026, 12, 1),
    description: str | None = None,
    counterparty: str | None = "MERCADONA",
    own_iban: str | None = "ES9100810000000000001234",
    balance_after: str | None = None,
) -> BankTransactionRecord:
    return BankTransactionRecord(
        entry_reference=ref,
        bank_status=status,
        amount=Decimal(amount),
        currency="EUR",
        booking_date=booking_date,
        value_date=booking_date,
        transaction_date=None,
        balance_after=Decimal(balance_after) if balance_after is not None else None,
        description=description if description is not None else f"Movimiento {ref}",
        counterparty=counterparty,
        own_iban=own_iban,
        raw={"entry_reference": ref},
    )


def authorized_session(
    session_id: str = "session-1",
    *,
    valid_until: datetime | None = None,
    uid_suffix: str = "",
) -> AuthorizedSession:
    return AuthorizedSession(
        session_id=session_id,
        aspsp_name="Banco Sabadell",
        aspsp_country="ES",
        valid_until=valid_until or NOW + timedelta(days=90),
        accounts=(
            AuthorizedAccount(
                uid=f"uid-main{uid_suffix}",
                identification_hash="hash-main",
                currency="EUR",
                iban="ES9100810000000000001234",
                name="Cuenta Online",
                product="Cuenta corriente",
                cash_account_type="CACC",
            ),
            AuthorizedAccount(
                uid=f"uid-savings{uid_suffix}",
                identification_hash="hash-savings",
                currency="EUR",
                iban="ES9100810000000000005678",
                name="Cuenta Ahorro",
                product=None,
                cash_account_type="CACC",
            ),
        ),
    )
