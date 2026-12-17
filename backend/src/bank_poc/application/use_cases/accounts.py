"""Connected accounts: consent and synchronization state, and their settings."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.errors import AccountNotFoundError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import (
    Account,
    BankSession,
    BankSessionStatus,
    SyncRun,
    SyncStatus,
    mask_iban,
    needs_catch_up,
)


@dataclass(frozen=True)
class AccountView:
    id: int
    name: str | None
    # Masked: never expose full account numbers
    iban: str | None
    currency: str
    ignored: bool

    @classmethod
    def of(cls, account: Account) -> AccountView:
        return cls(
            id=account.id,
            name=account.name,
            iban=mask_iban(account.iban),
            currency=account.currency,
            ignored=account.ignored,
        )


@dataclass(frozen=True)
class AccountInput:
    # Left out of the dashboard and the budgets (still synced and listed)
    ignored: bool


@dataclass(frozen=True)
class AccountStatusView:
    id: int
    name: str | None
    # Masked: never expose full account numbers
    iban: str | None
    currency: str
    ignored: bool
    transaction_count: int
    last_sync_at: datetime | None
    last_sync_status: SyncStatus | None
    last_sync_error: str | None


@dataclass(frozen=True)
class BankStatusView:
    connected: bool
    aspsp_name: str | None
    status: BankSessionStatus | None
    valid_until: datetime | None
    days_left: int | None
    expires_soon: bool
    reauthorization_required: bool
    accounts: list[AccountStatusView]


class AccountUseCases:
    def __init__(
        self, uow: UnitOfWork, *, consent_warning_days: int, clock: Clock = utc_now
    ) -> None:
        self._uow = uow
        self._warning_days = consent_warning_days
        self._clock = clock

    def bank_status(self) -> BankStatusView:
        """Consent validity (with expiry warning) and per-account sync state."""
        with self._uow as uow:
            bank_session = uow.bank_sessions.latest()
            accounts = self._account_statuses(uow)
        return self._bank_status(bank_session, accounts)

    def update_account(self, account_id: int, data: AccountInput) -> AccountView:
        with self._uow as uow:
            account = uow.accounts.get(account_id)
            if account is None:
                raise AccountNotFoundError(f"Account {account_id} not found")
            account.ignored = data.ignored
            uow.commit()
            return AccountView.of(account)

    def sync_runs(self, limit: int = 20) -> Sequence[SyncRun]:
        """Most recent runs first."""
        with self._uow as uow:
            return uow.sync_runs.list_recent(limit)

    def needs_sync_catch_up(self) -> bool:
        """Whether a sync is overdue (e.g. the app was down at the scheduled time)."""
        with self._uow as uow:
            last_success = uow.sync_runs.last_success_finished_at()
        return needs_catch_up(last_success, self._clock())

    @staticmethod
    def _account_statuses(uow: UnitOfWork) -> list[AccountStatusView]:
        counts = uow.transactions.count_by_account()
        accounts: list[AccountStatusView] = []
        for account in uow.accounts.list_all():
            last_run = uow.sync_runs.latest_for_account(account.id)
            accounts.append(
                AccountStatusView(
                    id=account.id,
                    name=account.name,
                    iban=mask_iban(account.iban),
                    currency=account.currency,
                    ignored=account.ignored,
                    transaction_count=counts.get(account.id, 0),
                    last_sync_at=last_run.finished_at if last_run else None,
                    last_sync_status=last_run.status if last_run else None,
                    last_sync_error=last_run.error if last_run else None,
                )
            )
        return accounts

    def _bank_status(
        self, bank_session: BankSession | None, accounts: list[AccountStatusView]
    ) -> BankStatusView:
        if bank_session is None:
            return BankStatusView(
                connected=False,
                aspsp_name=None,
                status=None,
                valid_until=None,
                days_left=None,
                expires_soon=False,
                reauthorization_required=True,
                accounts=accounts,
            )
        now = self._clock()
        active = bank_session.is_usable(now)
        days_left = bank_session.days_left(now)
        return BankStatusView(
            connected=active,
            aspsp_name=bank_session.aspsp_name,
            status=bank_session.effective_status(now),
            valid_until=bank_session.valid_until,
            days_left=days_left,
            expires_soon=active and days_left <= self._warning_days,
            reauthorization_required=not active,
            accounts=accounts,
        )
