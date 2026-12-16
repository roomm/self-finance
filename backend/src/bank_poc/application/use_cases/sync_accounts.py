"""Incremental transaction synchronization of every connected account."""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime

from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.errors import SyncAlreadyRunningError
from bank_poc.application.ports.bank_gateway import BankGateway, BankGatewayError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import upsert_transactions
from bank_poc.domain.banking import (
    Account,
    SyncRun,
    SyncStatus,
    needs_catch_up,
    sync_date_from,
)
from bank_poc.domain.errors import ConsentRequiredError

logger = logging.getLogger(__name__)

# One synchronization at a time per process (API, scheduler and CLI share it)
_sync_lock = threading.Lock()


@dataclass(frozen=True)
class SyncResult:
    run_id: int
    account_id: int | None
    status: SyncStatus
    fetched_count: int
    inserted_count: int
    error: str | None

    @classmethod
    def of(cls, run: SyncRun) -> SyncResult:
        return cls(
            run_id=run.id,
            account_id=run.account_id,
            status=run.status,
            fetched_count=run.fetched_count,
            inserted_count=run.inserted_count,
            error=run.error,
        )


class SyncAccounts:
    def __init__(
        self,
        uow: UnitOfWork,
        gateway: BankGateway,
        *,
        overlap_days: int,
        clock: Clock = utc_now,
    ) -> None:
        self._uow = uow
        self._gateway = gateway
        self._overlap_days = overlap_days
        self._clock = clock

    @staticmethod
    def is_running() -> bool:
        return _sync_lock.locked()

    def ensure_can_start(self) -> None:
        """Fail fast (before scheduling a background sync) if it cannot run."""
        if self.is_running():
            raise SyncAlreadyRunningError("A synchronization is already running")
        with self._uow as uow:
            if not uow.accounts.has_usable_consent(self._clock()):
                raise ConsentRequiredError("No active bank consent")

    def execute(self) -> list[SyncResult]:
        """Sync every account with an active consent; one `SyncRun` per account."""
        if not _sync_lock.acquire(blocking=False):
            raise SyncAlreadyRunningError("A synchronization is already running")
        try:
            with self._uow as uow:
                accounts = uow.accounts.list_with_active_consent()
                if not accounts:
                    raise ConsentRequiredError("No account with an active bank consent")
                return [self._sync_account(uow, account) for account in accounts]
        finally:
            _sync_lock.release()

    def run_in_background(self) -> None:
        """Entry point for background jobs: never raises, only logs."""
        try:
            self.execute()
        except (SyncAlreadyRunningError, ConsentRequiredError) as exc:
            logger.warning("Synchronization skipped: %s", exc)
        except Exception:
            logger.exception("Synchronization failed")

    def _sync_account(self, uow: UnitOfWork, account: Account) -> SyncResult:
        run = SyncRun.start(account.id, self._clock())
        uow.sync_runs.add(run)
        uow.commit()

        try:
            if account.bank_session is None:
                raise ConsentRequiredError("No active bank consent for this account")
            account.bank_session.ensure_usable(self._clock())
        except ConsentRequiredError as exc:
            # Keeps the consent marked as expired; the bank is not called
            return self._fail(uow, run, exc)

        try:
            date_from = sync_date_from(
                uow.transactions.latest_booked_date(account.id), self._overlap_days
            )
            stats = upsert_transactions(
                uow,
                account,
                self._gateway.iter_transactions(account.uid, date_from=date_from),
                remove_stale_pending=True,
                remove_stale_pending_since=date_from,
            )
            run.succeed(
                fetched=stats.fetched, inserted=stats.inserted, now=self._clock()
            )
            uow.commit()
        except Exception as exc:
            # Keep no partial data
            uow.rollback()
            if isinstance(exc, BankGatewayError):
                if exc.consent_lost and account.bank_session is not None:
                    account.bank_session.invalidate(revoked=exc.consent_revoked)
            else:
                logger.exception("Unexpected error syncing account %s", account.id)
            return self._fail(uow, run, exc)

        logger.info(
            "Account %s synced: %d fetched, %d new, %d updated, %d removed",
            account.id,
            stats.fetched,
            stats.inserted,
            stats.updated,
            stats.removed,
        )
        return SyncResult.of(run)

    def _fail(self, uow: UnitOfWork, run: SyncRun, exc: Exception) -> SyncResult:
        run.fail(str(exc), self._clock())
        uow.commit()
        return SyncResult.of(run)


class CheckSyncCatchUp:
    """Whether a sync is overdue (e.g. the app was down at the scheduled time)."""

    def __init__(self, uow: UnitOfWork, *, clock: Clock = utc_now) -> None:
        self._uow = uow
        self._clock = clock

    def execute(self) -> bool:
        with self._uow as uow:
            last_success: datetime | None = uow.sync_runs.last_success_finished_at()
        return needs_catch_up(last_success, self._clock())
