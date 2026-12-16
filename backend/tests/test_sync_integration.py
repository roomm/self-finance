"""Synchronization end to end: real database, real HTTP client, fake bank."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.domain.banking import (
    Account,
    BankSession,
    BankSessionStatus,
    SyncStatus,
)
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.enable_banking.gateway import EnableBankingGateway
from bank_poc.infrastructure.persistence.models import (
    BankSessionModel,
    SyncRunModel,
    TransactionModel,
)
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from tests.fake_bank import IBAN_MAIN, FakeBank, make_tx


def create_account(
    session_factory: sessionmaker[Session],
    *,
    uid: str = "uid-main",
    status: BankSessionStatus = BankSessionStatus.ACTIVE,
) -> None:
    with SqlAlchemyUnitOfWork(session_factory) as uow:
        uow.accounts.add(
            Account(
                identification_hash=f"hash-{uid}",
                uid=uid,
                currency="EUR",
                iban=IBAN_MAIN,
                bank_session=BankSession(
                    session_id=f"session-{uid}",
                    aspsp_name="Banco Sabadell",
                    aspsp_country="ES",
                    valid_until=datetime.now(UTC) + timedelta(days=60),
                    status=status,
                ),
            )
        )
        uow.commit()


@pytest.fixture
def sync(
    session_factory: sessionmaker[Session], bank_client: EnableBankingClient
) -> SyncAccounts:
    return SyncAccounts(
        SqlAlchemyUnitOfWork(session_factory),
        EnableBankingGateway(bank_client),
        overlap_days=7,
    )


def transaction_count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as db:
        return db.scalar(select(func.count()).select_from(TransactionModel)) or 0


def test_sync_paginates_and_is_incremental(
    sync: SyncAccounts,
    fake_bank: FakeBank,
    session_factory: sessionmaker[Session],
) -> None:
    create_account(session_factory)
    create_account(session_factory, uid="uid-old", status=BankSessionStatus.REVOKED)
    fake_bank.pages["uid-main"] = [
        [make_tx("1", "12.50", booking_date="2026-11-20")],
        [make_tx("2", "3.20", status="PDNG", booking_date=None)],
    ]

    [first] = sync.execute()
    [second] = sync.execute()

    assert (first.status, first.fetched_count, first.inserted_count) == (
        SyncStatus.SUCCESS,
        2,
        2,
    )
    assert (second.fetched_count, second.inserted_count) == (2, 0)
    requests = fake_bank.transaction_requests()
    assert {r.url.path for r in requests} == {"/accounts/uid-main/transactions"}
    assert requests[0].url.params.get("strategy") == "longest"
    assert requests[-1].url.params.get("date_from") == "2026-11-13"
    assert transaction_count(session_factory) == 2
    with session_factory() as db:
        tx = db.scalars(
            select(TransactionModel).where(TransactionModel.entry_reference == "1")
        ).one()
        assert tx.counterparty == "MERCADONA"
        assert tx.raw["entry_reference"] == "1"


def test_failed_page_rolls_back_the_account(
    sync: SyncAccounts,
    fake_bank: FakeBank,
    session_factory: sessionmaker[Session],
) -> None:
    create_account(session_factory)
    fake_bank.pages["uid-main"] = [[make_tx("1", "1.00")], [make_tx("2", "2.00")]]
    fake_bank.page_errors[1] = "WRONG_CONTINUATION_KEY"

    [result] = sync.execute()

    assert result.status == SyncStatus.FAILED
    assert result.error is not None and "WRONG_CONTINUATION_KEY" in result.error
    assert transaction_count(session_factory) == 0
    with session_factory() as db:
        assert (
            db.scalars(select(BankSessionModel.status)).one()
            == BankSessionStatus.ACTIVE
        )


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("EXPIRED_SESSION", BankSessionStatus.EXPIRED),
        ("REVOKED_SESSION", BankSessionStatus.REVOKED),
    ],
)
def test_bank_session_errors_invalidate_the_consent(
    sync: SyncAccounts,
    fake_bank: FakeBank,
    session_factory: sessionmaker[Session],
    error: str,
    expected: BankSessionStatus,
) -> None:
    create_account(session_factory)
    fake_bank.fail(401, error)

    [result] = sync.execute()

    assert result.status == SyncStatus.FAILED
    assert result.error is not None and error in result.error
    with session_factory() as db:
        status = db.scalars(select(BankSessionModel.status)).one()
        assert status == expected
        assert db.scalars(select(SyncRunModel.status)).one() == SyncStatus.FAILED
