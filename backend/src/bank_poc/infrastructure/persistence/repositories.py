"""SQLAlchemy implementations of the repository ports.

Queries run on the ORM models; results are returned as domain entities through
the session's `EntityTracker`.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, Select, delete, exists, false, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from bank_poc.application.ports.repositories import TransactionQuery, TransactionText
from bank_poc.domain.balances import BalanceEntry
from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    BankSessionStatus,
    SyncRun,
    SyncStatus,
    Transaction,
    TransactionStatus,
)
from bank_poc.domain.budgeting import Budget, Goal
from bank_poc.domain.categories import (
    Category,
    CategoryRule,
    CategorySource,
    TransactionCategory,
    strip_accents,
)
from bank_poc.domain.insights import SavedInsights
from bank_poc.domain.reports import LedgerEntry
from bank_poc.domain.settings import AISettings
from bank_poc.infrastructure.persistence.mappers import (
    ACCOUNTS,
    AI_SETTINGS,
    AUTH_REQUESTS,
    BANK_SESSIONS,
    BUDGETS,
    CATEGORIES,
    CATEGORY_RULES,
    GOALS,
    SYNC_RUNS,
    TRANSACTION_CATEGORIES,
    TRANSACTIONS,
    EntityTracker,
)
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    AISettingsModel,
    BankAuthRequestModel,
    BankSessionModel,
    BudgetModel,
    CategoryModel,
    CategoryRuleModel,
    DashboardInsightsModel,
    GoalModel,
    SyncRunModel,
    TransactionCategoryModel,
    TransactionModel,
)

# Keeps IN (...) lists well below database parameter limits
LOOKUP_CHUNK = 500

# Newest first; pending transactions (no booking date yet) are the newest
NEWEST_FIRST = (
    TransactionModel.booking_date.desc().nulls_first(),
    TransactionModel.id.desc(),
)


# The day a transaction counts on: booking date, or value date while pending
TRANSACTION_DAY = func.coalesce(
    TransactionModel.booking_date, TransactionModel.value_date
)

# Within a day, the bank's reference starts with the time (e.g. Sabadell's
# 20261215104601643662S1), and each sync stores the newest first
CHRONOLOGICAL = (
    TRANSACTION_DAY,
    TransactionModel.entry_reference.nulls_first(),
    TransactionModel.id.desc(),
)

# The transaction belongs to an account that is not ignored
IN_TRACKED_ACCOUNT = TransactionModel.account_id.in_(
    select(AccountModel.id).where(AccountModel.ignored == false())
)

RULE_ORDER = (CategoryRuleModel.priority, CategoryRuleModel.id)


def _chunks[T](items: Sequence[T]) -> list[Sequence[T]]:
    return [items[i : i + LOOKUP_CHUNK] for i in range(0, len(items), LOOKUP_CHUNK)]


def _newest_first_key(model: TransactionModel) -> tuple[bool, date, int]:
    # Python equivalent of NEWEST_FIRST, for sorting reversed
    return (model.booking_date is None, model.booking_date or date.min, model.id)


class _Repository:
    def __init__(self, tracker: EntityTracker) -> None:
        self._tracker = tracker

    @property
    def _session(self) -> Session:
        # Queries must see the pending entity changes
        self._tracker.flush()
        return self._tracker.session


class SqlAlchemyBankSessionRepository(_Repository):
    def add(self, bank_session: BankSession) -> None:
        self._tracker.add(bank_session)

    def get_by_session_id(self, session_id: str) -> BankSession | None:
        model = self._session.scalars(
            select(BankSessionModel).where(BankSessionModel.session_id == session_id)
        ).one_or_none()
        return self._tracker.load(BANK_SESSIONS, model) if model else None

    def latest(self) -> BankSession | None:
        model = self._session.scalars(
            select(BankSessionModel).order_by(
                BankSessionModel.created_at.desc(), BankSessionModel.id.desc()
            )
        ).first()
        return self._tracker.load(BANK_SESSIONS, model) if model else None


class SqlAlchemyBankAuthRequestRepository(_Repository):
    def add(self, request: BankAuthRequest) -> None:
        self._tracker.add(request)

    def get_by_state(self, state: str) -> BankAuthRequest | None:
        model = self._session.scalars(
            select(BankAuthRequestModel).where(BankAuthRequestModel.state == state)
        ).one_or_none()
        return self._tracker.load(AUTH_REQUESTS, model) if model else None

    def delete_created_before(self, cutoff: datetime) -> None:
        self._session.execute(
            delete(BankAuthRequestModel).where(BankAuthRequestModel.created_at < cutoff)
        )


class SqlAlchemyAccountRepository(_Repository):
    def add(self, account: Account) -> None:
        self._tracker.add(account)

    def get(self, account_id: int) -> Account | None:
        model = self._session.get(AccountModel, account_id)
        return self._tracker.load(ACCOUNTS, model) if model else None

    def get_by_uid(self, uid: str) -> Account | None:
        return self._one(select(AccountModel).where(AccountModel.uid == uid))

    def get_by_identification_hash(self, identification_hash: str) -> Account | None:
        return self._one(
            select(AccountModel).where(
                AccountModel.identification_hash == identification_hash
            )
        )

    def get_by_iban(self, iban: str) -> Account | None:
        model = self._session.scalars(
            select(AccountModel)
            .where(AccountModel.iban == iban)
            .order_by(AccountModel.id)
        ).first()
        return self._tracker.load(ACCOUNTS, model) if model else None

    def list_all(self) -> Sequence[Account]:
        return self._tracker.load_all(
            ACCOUNTS,
            self._session.scalars(select(AccountModel).order_by(AccountModel.id)),
        )

    def list_with_active_consent(self) -> Sequence[Account]:
        return self._tracker.load_all(
            ACCOUNTS,
            self._session.scalars(
                select(AccountModel)
                .join(AccountModel.bank_session)
                .where(BankSessionModel.status == BankSessionStatus.ACTIVE)
                .order_by(AccountModel.id)
            ),
        )

    def has_usable_consent(self, now: datetime) -> bool:
        return bool(
            self._session.scalar(
                select(
                    exists().where(
                        AccountModel.bank_session_id == BankSessionModel.id,
                        BankSessionModel.status == BankSessionStatus.ACTIVE,
                        BankSessionModel.valid_until > now,
                    )
                )
            )
        )

    def _one(self, query: Select[AccountModel]) -> Account | None:
        model = self._session.scalars(query).one_or_none()
        return self._tracker.load(ACCOUNTS, model) if model else None


class SqlAlchemyTransactionRepository(_Repository):
    def add(self, transaction: Transaction) -> None:
        self._tracker.add(transaction)

    def delete(self, transaction: Transaction) -> None:
        self._tracker.delete(transaction)

    def get(self, transaction_id: int) -> Transaction | None:
        model = self._session.get(TransactionModel, transaction_id)
        return self._tracker.load(TRANSACTIONS, model) if model else None

    def get_many(self, ids: Sequence[int]) -> dict[int, Transaction]:
        found: dict[int, Transaction] = {}
        session = self._session
        for chunk in _chunks(list(dict.fromkeys(ids))):
            models = session.scalars(
                select(TransactionModel).where(TransactionModel.id.in_(chunk))
            )
            for transaction in self._tracker.load_all(TRANSACTIONS, models):
                found[transaction.id] = transaction
        return found

    def list_uncategorized(
        self, *, ids: Sequence[int] | None = None, limit: int | None = None
    ) -> Sequence[Transaction]:
        query = (
            select(TransactionModel)
            .outerjoin(
                TransactionCategoryModel,
                TransactionCategoryModel.transaction_id == TransactionModel.id,
            )
            .where(TransactionCategoryModel.transaction_id.is_(None))
        )
        session = self._session
        if ids is None:
            models = list(session.scalars(query.order_by(*NEWEST_FIRST).limit(limit)))
        else:
            models = sorted(
                (
                    model
                    for chunk in _chunks(list(dict.fromkeys(ids)))
                    for model in session.scalars(
                        query.where(TransactionModel.id.in_(chunk))
                    )
                ),
                key=_newest_first_key,
                reverse=True,
            )[:limit]
        return self._tracker.load_all(TRANSACTIONS, models)

    def find_by_dedup_hashes(self, hashes: Sequence[str]) -> dict[str, Transaction]:
        found: dict[str, Transaction] = {}
        session = self._session
        for chunk in _chunks(hashes):
            models = session.scalars(
                select(TransactionModel).where(TransactionModel.dedup_hash.in_(chunk))
            )
            for transaction in self._tracker.load_all(TRANSACTIONS, models):
                found[transaction.dedup_hash] = transaction
        return found

    def latest_booked_date(self, account_id: int) -> date | None:
        return self._session.scalar(
            select(func.max(TransactionModel.booking_date)).where(
                TransactionModel.account_id == account_id,
                TransactionModel.status == TransactionStatus.BOOKED,
            )
        )

    def pending_for_account(
        self, account_id: int, *, since: date | None = None
    ) -> Sequence[Transaction]:
        query = select(TransactionModel).where(
            TransactionModel.account_id == account_id,
            TransactionModel.status == TransactionStatus.PENDING,
        )
        if since is not None:
            query = query.where(
                or_(
                    TransactionModel.booking_date >= since,
                    TransactionModel.booking_date.is_(None),
                )
            )
        return self._tracker.load_all(TRANSACTIONS, self._session.scalars(query))

    def count_by_account(self) -> dict[int, int]:
        rows = self._session.execute(
            select(TransactionModel.account_id, func.count()).group_by(
                TransactionModel.account_id
            )
        )
        return {account_id: count for account_id, count in rows}

    def search(
        self, query: TransactionQuery, *, limit: int | None, offset: int = 0
    ) -> Sequence[Transaction]:
        models = self._session.scalars(
            select(TransactionModel)
            .where(*_transaction_filters(query))
            .order_by(*NEWEST_FIRST)
            .limit(limit)
            .offset(offset)
        )
        return self._tracker.load_all(TRANSACTIONS, models)

    def count(self, query: TransactionQuery) -> int:
        return (
            self._session.scalar(
                select(func.count())
                .select_from(TransactionModel)
                .where(*_transaction_filters(query))
            )
            or 0
        )

    def ledger(
        self, date_from: date, date_to: date, *, account_id: int | None = None
    ) -> Sequence[LedgerEntry]:
        query = (
            select(
                TRANSACTION_DAY,
                TransactionModel.amount,
                TransactionCategoryModel.category_id,
            )
            .outerjoin(
                TransactionCategoryModel,
                TransactionCategoryModel.transaction_id == TransactionModel.id,
            )
            .where(date_from <= TRANSACTION_DAY, date_to >= TRANSACTION_DAY)
        )
        if account_id is not None:
            query = query.where(TransactionModel.account_id == account_id)
        else:
            query = query.where(IN_TRACKED_ACCOUNT)
        return [
            LedgerEntry(day, amount, category_id)
            for day, amount, category_id in self._session.execute(query)
        ]

    def balance_history(self) -> Sequence[BalanceEntry]:
        query = (
            select(
                TransactionModel.account_id,
                TRANSACTION_DAY,
                TransactionModel.amount,
                TransactionModel.balance_after,
            )
            .where(
                TransactionModel.status == TransactionStatus.BOOKED,
                TRANSACTION_DAY.is_not(None),
                IN_TRACKED_ACCOUNT,
            )
            .order_by(*CHRONOLOGICAL)
        )
        return [BalanceEntry(*row) for row in self._session.execute(query)]

    def list_texts(self) -> Sequence[TransactionText]:
        rows = self._session.execute(
            select(
                TransactionModel.id,
                TransactionModel.description,
                TransactionModel.counterparty,
            ).order_by(*NEWEST_FIRST)
        )
        return [TransactionText(*row) for row in rows]


def _transaction_filters(query: TransactionQuery) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = []
    if query.date_from is not None:
        filters.append(query.date_from <= TRANSACTION_DAY)
    if query.date_to is not None:
        filters.append(query.date_to >= TRANSACTION_DAY)
    if query.account_id is not None:
        filters.append(TransactionModel.account_id == query.account_id)
    categorized = exists().where(
        TransactionCategoryModel.transaction_id == TransactionModel.id
    )
    if query.category_ids is not None:
        filters.append(
            categorized.where(
                TransactionCategoryModel.category_id.in_(sorted(query.category_ids))
            )
        )
    if query.uncategorized:
        filters.append(~categorized)
    if query.min_amount is not None:
        filters.append(TransactionModel.amount >= query.min_amount)
    if query.max_amount is not None:
        filters.append(TransactionModel.amount <= query.max_amount)
    if query.text:
        needles = dict.fromkeys([query.text, strip_accents(query.text)])
        filters.append(
            or_(
                *(
                    column.icontains(needle, autoescape=True)
                    for needle in needles
                    for column in (
                        TransactionModel.description,
                        TransactionModel.counterparty,
                    )
                )
            )
        )
    return filters


class SqlAlchemyCategoryRepository(_Repository):
    def add(self, category: Category) -> None:
        self._tracker.add(category)

    def delete(self, category: Category) -> None:
        # Pending changes (e.g. moving its transactions) go first
        self._tracker.flush()
        self._tracker.delete(category)

    def get(self, category_id: int) -> Category | None:
        model = self._session.get(CategoryModel, category_id)
        return self._tracker.load(CATEGORIES, model) if model else None

    def list_all(self) -> Sequence[Category]:
        return self._tracker.load_all(
            CATEGORIES,
            self._session.scalars(select(CategoryModel).order_by(CategoryModel.id)),
        )


class SqlAlchemyCategoryRuleRepository(_Repository):
    def add(self, rule: CategoryRule) -> None:
        self._tracker.add(rule)

    def delete(self, rule: CategoryRule) -> None:
        self._tracker.flush()
        self._tracker.delete(rule)

    def get(self, rule_id: int) -> CategoryRule | None:
        model = self._session.get(CategoryRuleModel, rule_id)
        return self._tracker.load(CATEGORY_RULES, model) if model else None

    def list_all(self) -> Sequence[CategoryRule]:
        return self._load(select(CategoryRuleModel))

    def list_by_category(self, category_id: int) -> Sequence[CategoryRule]:
        return self._load(
            select(CategoryRuleModel).where(
                CategoryRuleModel.category_id == category_id
            )
        )

    def list_active(self) -> Sequence[CategoryRule]:
        return self._load(select(CategoryRuleModel).where(CategoryRuleModel.is_active))

    def _load(self, query: Select[CategoryRuleModel]) -> Sequence[CategoryRule]:
        return self._tracker.load_all(
            CATEGORY_RULES, self._session.scalars(query.order_by(*RULE_ORDER))
        )


def _pending_review(threshold: Decimal) -> list[ColumnElement[bool]]:
    return [
        TransactionCategoryModel.source == CategorySource.AI,
        TransactionCategoryModel.confirmed == false(),
        or_(
            TransactionCategoryModel.confidence.is_(None),
            TransactionCategoryModel.confidence < threshold,
        ),
    ]


class SqlAlchemyTransactionCategoryRepository(_Repository):
    def add(self, assignment: TransactionCategory) -> None:
        self._tracker.add(assignment)

    def get(self, transaction_id: int) -> TransactionCategory | None:
        model = self._session.get(TransactionCategoryModel, transaction_id)
        return self._tracker.load(TRANSACTION_CATEGORIES, model) if model else None

    def get_many(
        self, transaction_ids: Sequence[int]
    ) -> dict[int, TransactionCategory]:
        found: dict[int, TransactionCategory] = {}
        for chunk in _chunks(list(dict.fromkeys(transaction_ids))):
            for assignment in self._load(
                select(TransactionCategoryModel).where(
                    TransactionCategoryModel.transaction_id.in_(chunk)
                )
            ):
                found[assignment.transaction_id] = assignment
        return found

    def list_by_category(self, category_id: int) -> Sequence[TransactionCategory]:
        return self._load(
            select(TransactionCategoryModel).where(
                TransactionCategoryModel.category_id == category_id
            )
        )

    def list_by_rule(self, rule_id: int) -> Sequence[TransactionCategory]:
        return self._load(
            select(TransactionCategoryModel).where(
                TransactionCategoryModel.rule_id == rule_id
            )
        )

    def list_unconfirmed_ai(self) -> Sequence[TransactionCategory]:
        return self._load(
            select(TransactionCategoryModel).where(
                TransactionCategoryModel.source == CategorySource.AI,
                TransactionCategoryModel.confirmed == false(),
            )
        )

    def list_confirmed(self, limit: int) -> Sequence[TransactionCategory]:
        return self._load(
            select(TransactionCategoryModel)
            .where(TransactionCategoryModel.confirmed)
            .order_by(
                TransactionCategoryModel.updated_at.desc(),
                TransactionCategoryModel.transaction_id.desc(),
            )
            .limit(limit)
        )

    def pending_review(
        self, threshold: Decimal, *, limit: int, offset: int = 0
    ) -> Sequence[TransactionCategory]:
        return self._load(
            select(TransactionCategoryModel)
            .join(
                TransactionModel,
                TransactionModel.id == TransactionCategoryModel.transaction_id,
            )
            .where(*_pending_review(threshold))
            .order_by(*NEWEST_FIRST)
            .limit(limit)
            .offset(offset)
        )

    def count_pending_review(self, threshold: Decimal) -> int:
        return (
            self._session.scalar(
                select(func.count())
                .select_from(TransactionCategoryModel)
                .where(*_pending_review(threshold))
            )
            or 0
        )

    def _load(
        self, query: Select[TransactionCategoryModel]
    ) -> Sequence[TransactionCategory]:
        return self._tracker.load_all(
            TRANSACTION_CATEGORIES, self._session.scalars(query)
        )


class SqlAlchemySyncRunRepository(_Repository):
    def add(self, run: SyncRun) -> None:
        self._tracker.add(run)

    def latest_for_account(self, account_id: int) -> SyncRun | None:
        model = self._session.scalars(
            select(SyncRunModel)
            .where(SyncRunModel.account_id == account_id)
            .order_by(SyncRunModel.started_at.desc(), SyncRunModel.id.desc())
        ).first()
        return self._tracker.load(SYNC_RUNS, model) if model else None

    def list_recent(self, limit: int) -> Sequence[SyncRun]:
        return self._tracker.load_all(
            SYNC_RUNS,
            self._session.scalars(
                select(SyncRunModel)
                .order_by(SyncRunModel.started_at.desc(), SyncRunModel.id.desc())
                .limit(limit)
            ),
        )

    def last_success_finished_at(self) -> datetime | None:
        return self._session.scalar(
            select(func.max(SyncRunModel.finished_at)).where(
                SyncRunModel.status == SyncStatus.SUCCESS
            )
        )


class SqlAlchemyBudgetRepository(_Repository):
    def add(self, budget: Budget) -> None:
        self._tracker.add(budget)

    def delete(self, budget: Budget) -> None:
        self._tracker.delete(budget)

    def get(self, budget_id: int) -> Budget | None:
        model = self._session.get(BudgetModel, budget_id)
        return self._tracker.load(BUDGETS, model) if model else None

    def list_all(self) -> Sequence[Budget]:
        return self._tracker.load_all(
            BUDGETS,
            self._session.scalars(
                select(BudgetModel).order_by(
                    BudgetModel.category_id, BudgetModel.start_month
                )
            ),
        )


class SqlAlchemyGoalRepository(_Repository):
    def add(self, goal: Goal) -> None:
        self._tracker.add(goal)

    def delete(self, goal: Goal) -> None:
        self._tracker.delete(goal)

    def get(self, goal_id: int) -> Goal | None:
        model = self._session.get(GoalModel, goal_id)
        return self._tracker.load(GOALS, model) if model else None

    def list_all(self) -> Sequence[Goal]:
        return self._tracker.load_all(
            GOALS, self._session.scalars(select(GoalModel).order_by(GoalModel.id))
        )


class SqlAlchemyInsightsRepository(_Repository):
    def get(self, month: date) -> SavedInsights | None:
        model = self._session.get(DashboardInsightsModel, month)
        if model is None:
            return None
        return SavedInsights(
            model.month, model.summary, model.recommendations, model.generated_at
        )

    def save(self, insights: SavedInsights) -> None:
        session = self._session
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            statement = pg_insert(DashboardInsightsModel)
        elif dialect == "sqlite":
            statement = sqlite_insert(DashboardInsightsModel)
        else:
            raise RuntimeError(f"Unsupported database for insights: {dialect}")
        values = {
            "summary": insights.summary,
            "recommendations": insights.recommendations,
            "generated_at": insights.generated_at,
        }
        session.execute(
            statement.values(month=insights.month, **values).on_conflict_do_update(
                index_elements=[DashboardInsightsModel.month], set_=values
            )
        )


class SqlAlchemyAISettingsRepository(_Repository):
    def get(self) -> AISettings | None:
        model = self._session.get(AISettingsModel, 1)
        return self._tracker.load(AI_SETTINGS, model) if model else None

    def add(self, settings: AISettings) -> None:
        self._tracker.add(settings)
