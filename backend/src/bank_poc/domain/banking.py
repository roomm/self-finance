"""Bank connection entities: consents, accounts, transactions and sync runs.

Entities are plain dataclasses with no persistence code; the infrastructure
layer translates them to and from its ORM models. `id` is assigned by the
database, so it is only available once the entity has been persisted.
"""

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from bank_poc.domain.errors import AuthorizationError, ConsentRequiredError

# PSD2 consents last at most 180 days; leave a small margin
MAX_CONSENT = timedelta(days=180)
DEFAULT_CONSENT = timedelta(days=10)
CONSENT_MARGIN = timedelta(minutes=1)
AUTH_REQUEST_TTL = timedelta(minutes=30)
CATCH_UP_AFTER = timedelta(hours=24)
# Bank statuses for transactions that will never be booked
DISCARDED_BANK_STATUSES = frozenset({"CNCL", "RJCT"})
COUNTERPARTY_MAX_LENGTH = 200
SYNC_ERROR_MAX_LENGTH = 2000


class BankSessionStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class TransactionStatus(StrEnum):
    BOOKED = "BOOK"
    PENDING = "PDNG"


class SyncStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


def consent_valid_until(
    now: datetime, maximum_validity_seconds: int | None
) -> datetime:
    """Longest consent the bank allows, capped by PSD2."""
    validity = DEFAULT_CONSENT
    if maximum_validity_seconds:
        validity = timedelta(seconds=maximum_validity_seconds)
    return now + min(validity, MAX_CONSENT) - CONSENT_MARGIN


def sync_date_from(last_booked: date | None, overlap_days: int) -> date | None:
    """Start of the incremental window; `None` requests the full history."""
    return last_booked - timedelta(days=overlap_days) if last_booked else None


def needs_catch_up(last_success: datetime | None, now: datetime) -> bool:
    return last_success is None or now - last_success > CATCH_UP_AFTER


def mask_iban(iban: str | None) -> str | None:
    """Keep only the country code and the last 4 digits: ES**************1234."""
    if not iban:
        return None
    compact = iban.replace(" ", "")
    if len(compact) <= 6:
        return "*" * len(compact)
    return f"{compact[:2]}{'*' * (len(compact) - 6)}{compact[-4:]}"


@dataclass(eq=False)
class BankSession:
    """A PSD2 consent granted by the user to read their accounts."""

    session_id: str
    aspsp_name: str
    aspsp_country: str
    valid_until: datetime
    status: BankSessionStatus = BankSessionStatus.ACTIVE
    id: int = field(init=False)

    @classmethod
    def authorized(
        cls,
        session_id: str,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        now: datetime,
    ) -> BankSession:
        bank_session = cls(session_id, aspsp_name, aspsp_country, valid_until)
        bank_session.renew(
            aspsp_name=aspsp_name,
            aspsp_country=aspsp_country,
            valid_until=valid_until,
            now=now,
        )
        return bank_session

    def renew(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        now: datetime,
    ) -> None:
        self.aspsp_name = aspsp_name
        self.aspsp_country = aspsp_country
        self.valid_until = valid_until
        self.status = (
            BankSessionStatus.ACTIVE if valid_until > now else BankSessionStatus.EXPIRED
        )

    def is_usable(self, now: datetime) -> bool:
        return self.status == BankSessionStatus.ACTIVE and self.valid_until > now

    def ensure_usable(self, now: datetime) -> None:
        """Raise if the consent cannot be used; an outdated one is marked expired."""
        if self.status != BankSessionStatus.ACTIVE:
            raise ConsentRequiredError("No active bank consent for this account")
        if self.valid_until <= now:
            self.status = BankSessionStatus.EXPIRED
            raise ConsentRequiredError("The bank consent has expired")

    def effective_status(self, now: datetime) -> BankSessionStatus:
        if self.status == BankSessionStatus.ACTIVE and self.valid_until <= now:
            return BankSessionStatus.EXPIRED
        return self.status

    def days_left(self, now: datetime) -> int:
        return max(0, (self.valid_until - now).days)

    def invalidate(self, *, revoked: bool) -> None:
        """The bank rejected the consent."""
        self.status = (
            BankSessionStatus.REVOKED if revoked else BankSessionStatus.EXPIRED
        )


@dataclass(eq=False)
class BankAuthRequest:
    """A started authorization waiting for its callback (validates `state`)."""

    state: str
    aspsp_name: str
    aspsp_country: str
    created_at: datetime
    consumed_at: datetime | None = None
    id: int = field(init=False)

    @classmethod
    def new(
        cls, *, aspsp_name: str, aspsp_country: str, now: datetime
    ) -> BankAuthRequest:
        return cls(secrets.token_urlsafe(32), aspsp_name, aspsp_country, now)

    def consume(self, now: datetime) -> None:
        """Accept the callback; a request can only be used once."""
        if self.consumed_at is not None:
            raise AuthorizationError("invalid_state", "Unknown or already used state")
        if now - self.created_at > AUTH_REQUEST_TTL:
            raise AuthorizationError("expired_state", "Authorization request expired")
        self.consumed_at = now


@dataclass(eq=False)
class Account:
    # Stable across consents; `uid` changes every time the bank is re-authorized
    identification_hash: str
    uid: str
    currency: str
    bank_session: BankSession | None = None
    iban: str | None = None
    name: str | None = None
    product: str | None = None
    cash_account_type: str | None = None
    # Still synced and listed, but left out of the dashboard and the budgets
    ignored: bool = False
    id: int = field(init=False)

    def reconnect(
        self,
        bank_session: BankSession,
        *,
        uid: str,
        currency: str,
        iban: str | None,
        name: str | None,
        product: str | None,
        cash_account_type: str | None,
    ) -> None:
        """Link the account to a new consent, keeping its transactions."""
        self.bank_session = bank_session
        self.uid = uid
        self.currency = currency
        self.iban = iban
        self.name = name
        self.product = product
        self.cash_account_type = cash_account_type


@dataclass(frozen=True)
class BankTransactionRecord:
    """A transaction as reported by the bank, already normalized."""

    entry_reference: str | None
    # Bank status code (BOOK, PDNG, CNCL, RJCT...)
    bank_status: str
    # Signed: negative for debits, positive for credits
    amount: Decimal
    currency: str
    booking_date: date | None
    value_date: date | None
    transaction_date: date | None
    balance_after: Decimal | None
    description: str
    counterparty: str | None
    # IBAN of the account the transaction belongs to, when reported
    own_iban: str | None
    raw: dict[str, Any] = field(compare=False)

    @property
    def is_discarded(self) -> bool:
        return self.bank_status in DISCARDED_BANK_STATUSES

    @property
    def status(self) -> TransactionStatus:
        if self.bank_status == "BOOK":
            return TransactionStatus.BOOKED
        return TransactionStatus.PENDING


def dedup_hash(identification_hash: str, record: BankTransactionRecord) -> str:
    """Stable identifier of a bank transaction within an account.

    Do not change: stored transactions are matched by this value.
    """
    if record.entry_reference:
        key = f"{identification_hash}|ref|{record.entry_reference}"
    else:
        key = "|".join(
            str(part)
            for part in (
                identification_hash,
                "fallback",
                record.booking_date,
                record.value_date,
                record.amount,
                record.currency,
                record.balance_after if record.balance_after is not None else "",
                record.description,
            )
        )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@dataclass(eq=False)
class Transaction:
    account_id: int
    dedup_hash: str
    status: TransactionStatus
    amount: Decimal
    currency: str
    raw: dict[str, Any]
    entry_reference: str | None = None
    booking_date: date | None = None
    value_date: date | None = None
    transaction_date: date | None = None
    balance_after: Decimal | None = None
    description: str = ""
    counterparty: str | None = None
    id: int = field(init=False)

    @classmethod
    def from_record(
        cls, account_id: int, hash_: str, record: BankTransactionRecord
    ) -> Transaction:
        return cls(account_id=account_id, dedup_hash=hash_, **_values(record))

    def update_from(self, record: BankTransactionRecord) -> bool:
        """Apply the bank's latest data (e.g. pending -> booked). True if changed."""
        changed = False
        for key, value in _values(record).items():
            if getattr(self, key) != value:
                setattr(self, key, value)
                changed = True
        return changed


def _values(record: BankTransactionRecord) -> dict[str, Any]:
    counterparty = record.counterparty
    return {
        "entry_reference": record.entry_reference,
        "status": record.status,
        "booking_date": record.booking_date,
        "value_date": record.value_date,
        "transaction_date": record.transaction_date,
        "amount": record.amount,
        "currency": record.currency,
        "balance_after": record.balance_after,
        "description": record.description,
        "counterparty": counterparty[:COUNTERPARTY_MAX_LENGTH]
        if counterparty
        else None,
        "raw": record.raw,
    }


@dataclass(eq=False)
class SyncRun:
    """One synchronization attempt of an account."""

    account_id: int | None
    started_at: datetime
    status: SyncStatus = SyncStatus.RUNNING
    finished_at: datetime | None = None
    fetched_count: int = 0
    inserted_count: int = 0
    error: str | None = None
    id: int = field(init=False)

    @classmethod
    def start(cls, account_id: int, now: datetime) -> SyncRun:
        return cls(account_id=account_id, started_at=now)

    def succeed(self, *, fetched: int, inserted: int, now: datetime) -> None:
        self.status = SyncStatus.SUCCESS
        self.fetched_count = fetched
        self.inserted_count = inserted
        self.error = None
        self.finished_at = now

    def fail(self, error: str, now: datetime) -> None:
        self.status = SyncStatus.FAILED
        self.error = error[:SYNC_ERROR_MAX_LENGTH]
        self.finished_at = now
