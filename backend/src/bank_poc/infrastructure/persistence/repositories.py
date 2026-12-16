"""SQLAlchemy implementations of the repository ports.

Queries run on the ORM models; results are returned as domain entities through
the session's `EntityTracker`.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, Select, delete, exists, false, func, or_, select
from sqlalchemy.orm import Session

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
from bank_poc.domain.categories import (
    Category,
    CategoryRule,
    CategorySource,
    TransactionCategory,
)
from bank_poc.infrastructure.persistence.mappers import (
    ACCOUNTS,
    AUTH_REQUESTS,
    BANK_SESSIONS,
    CATEGORIES,
    CATEGORY_RULES,
    SYNC_RUNS,
    TRANSACTION_CATEGORIES,
    TRANSACTIONS,
    EntityTracker,
)
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankAuthRequestModel,
    BankSessionModel,
    CategoryModel,
    CategoryRuleModel,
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


class SqlAlchemyCategoryRepository(_Repository):
    def add(self, category: Category) -> None:
        self._tracker.add(category)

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

    def list_active(self) -> Sequence[CategoryRule]:
        return self._tracker.load_all(
            CATEGORY_RULES,
            self._session.scalars(
                select(CategoryRuleModel)
                .where(CategoryRuleModel.is_active)
                .order_by(CategoryRuleModel.priority, CategoryRuleModel.id)
            ),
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
