"""Import a consent and transactions downloaded outside the app (the old POC)."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.errors import AccountNotFoundError
from bank_poc.application.ports.bank_gateway import AuthorizedSession
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import (
    UpsertStats,
    save_authorized_session,
    upsert_transactions,
)
from bank_poc.domain.banking import (
    Account,
    BankSessionStatus,
    BankTransactionRecord,
    mask_iban,
)


@dataclass(frozen=True)
class ImportedSession:
    status: BankSessionStatus
    account_count: int


@dataclass(frozen=True)
class ImportedTransactions:
    masked_iban: str | None
    stats: UpsertStats


class ImportBankSession:
    def __init__(self, uow: UnitOfWork, *, clock: Clock = utc_now) -> None:
        self._uow = uow
        self._clock = clock

    def execute(self, session: AuthorizedSession) -> ImportedSession:
        with self._uow as uow:
            bank_session = save_authorized_session(uow, session, self._clock())
            uow.commit()
            return ImportedSession(bank_session.status, len(session.accounts))


class ImportTransactions:
    """Upsert transactions of one account (stale pending ones are kept)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(
        self, records: Sequence[BankTransactionRecord], *, account_uid: str | None
    ) -> ImportedTransactions:
        with self._uow as uow:
            account = self._find_account(uow, records, account_uid)
            stats = upsert_transactions(uow, account, records)
            uow.commit()
            return ImportedTransactions(mask_iban(account.iban), stats)

    @staticmethod
    def _find_account(
        uow: UnitOfWork,
        records: Sequence[BankTransactionRecord],
        account_uid: str | None,
    ) -> Account:
        if account_uid:
            account = uow.accounts.get_by_uid(account_uid)
            if account is None:
                raise AccountNotFoundError(f"Unknown account uid: {account_uid}")
            return account

        # The account the transactions belong to is the most reported own IBAN
        ibans = Counter(record.own_iban for record in records if record.own_iban)
        for iban, _count in ibans.most_common():
            account = uow.accounts.get_by_iban(iban)
            if account is not None:
                return account
        raise AccountNotFoundError(
            "Could not detect the account of the transactions; specify its uid"
        )
