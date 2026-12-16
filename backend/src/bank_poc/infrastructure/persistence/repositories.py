"""SQLAlchemy implementations of the repository ports.

Queries run on the ORM models; results are returned as domain entities through
the session's `EntityTracker`.
"""

from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import Select, delete, exists, func, or_, select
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
from bank_poc.infrastructure.persistence.mappers import (
    ACCOUNTS,
    AUTH_REQUESTS,
    BANK_SESSIONS,
    SYNC_RUNS,
    TRANSACTIONS,
    EntityTracker,
)
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankAuthRequestModel,
    BankSessionModel,
    SyncRunModel,
    TransactionModel,
)

# Keeps IN (...) lists well below database parameter limits
LOOKUP_CHUNK = 500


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

    def find_by_dedup_hashes(self, hashes: Sequence[str]) -> dict[str, Transaction]:
        found: dict[str, Transaction] = {}
        session = self._session
        for start in range(0, len(hashes), LOOKUP_CHUNK):
            chunk = hashes[start : start + LOOKUP_CHUNK]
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
