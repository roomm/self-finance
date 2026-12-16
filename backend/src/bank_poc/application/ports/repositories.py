"""Repository interfaces: collection-like access to the domain entities."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    SyncRun,
    Transaction,
)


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

    def find_by_dedup_hashes(self, hashes: Sequence[str]) -> dict[str, Transaction]: ...

    def latest_booked_date(self, account_id: int) -> date | None: ...

    def pending_for_account(
        self, account_id: int, *, since: date | None = None
    ) -> Sequence[Transaction]:
        """Pending transactions booked on/after `since` or without booking date."""
        ...

    def count_by_account(self) -> dict[int, int]: ...


class SyncRunRepository(Protocol):
    def add(self, run: SyncRun) -> None: ...

    def latest_for_account(self, account_id: int) -> SyncRun | None: ...

    def list_recent(self, limit: int) -> Sequence[SyncRun]: ...

    def last_success_finished_at(self) -> datetime | None: ...
