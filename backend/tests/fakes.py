"""In-memory adapters for testing the use cases without database or bank."""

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
        if getattr(obj, "id", None) is None:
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
) -> BankTransactionRecord:
    return BankTransactionRecord(
        entry_reference=ref,
        bank_status=status,
        amount=Decimal(amount),
        currency="EUR",
        booking_date=booking_date,
        value_date=booking_date,
        transaction_date=None,
        balance_after=None,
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
