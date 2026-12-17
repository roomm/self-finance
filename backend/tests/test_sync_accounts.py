from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from bank_poc.application.errors import SyncAlreadyRunningError
from bank_poc.application.services import upsert_transactions
from bank_poc.application.use_cases import synchronization as sync_module
from bank_poc.application.use_cases.accounts import AccountUseCases
from bank_poc.application.use_cases.synchronization import SyncUseCases
from bank_poc.domain.banking import (
    Account,
    BankSessionStatus,
    SyncRun,
    SyncStatus,
    Transaction,
    TransactionStatus,
)
from bank_poc.domain.errors import ConsentRequiredError
from tests.fakes import (
    NOW,
    FakeGateway,
    FakeGatewayError,
    InMemoryUnitOfWork,
    make_record,
)


@pytest.fixture
def uow() -> InMemoryUnitOfWork:
    return InMemoryUnitOfWork()


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


def sync(
    uow: InMemoryUnitOfWork, gateway: FakeGateway, *, overlap_days: int = 7
) -> SyncUseCases:
    return SyncUseCases(uow, gateway, overlap_days=overlap_days, clock=lambda: NOW)


def transactions_of(uow: InMemoryUnitOfWork, account: Account) -> list[Transaction]:
    rows: list[Transaction] = uow.store.all(Transaction)
    return sorted(
        (t for t in rows if t.account_id == account.id),
        key=lambda t: t.entry_reference or "",
    )


def test_first_sync_fetches_full_history(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-12.50"),
        make_record("2", "1500.00"),
        make_record("3", "-3.20", status="PDNG", booking_date=None),
    ]

    [result] = sync(uow, gateway).sync()

    assert result.status == SyncStatus.SUCCESS
    assert (result.fetched_count, result.inserted_count) == (3, 3)
    assert result.error is None
    assert gateway.transaction_calls == [("uid-main", None)]
    rows = transactions_of(uow, account)
    assert [r.amount for r in rows] == [
        Decimal("-12.50"),
        Decimal("1500.00"),
        Decimal("-3.20"),
    ]
    assert [r.status for r in rows] == [
        TransactionStatus.BOOKED,
        TransactionStatus.BOOKED,
        TransactionStatus.PENDING,
    ]
    [run] = uow.store.all(SyncRun)
    assert run.finished_at == NOW


def test_resync_is_incremental_and_idempotent(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-10", booking_date=date(2026, 11, 20)),
        make_record("2", "-20"),
    ]
    sync(uow, gateway).sync()

    [result] = sync(uow, gateway).sync()

    assert (result.fetched_count, result.inserted_count) == (2, 0)
    assert len(transactions_of(uow, account)) == 2
    assert gateway.transaction_calls[1] == ("uid-main", date(2026, 11, 24))


def test_date_overlap_uses_last_booked_date(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-1", booking_date=date(2026, 10, 1)),
        make_record("P", "-1", status="PDNG", booking_date=date(2026, 12, 15)),
    ]
    sync(uow, gateway, overlap_days=3).sync()
    sync(uow, gateway, overlap_days=3).sync()

    assert gateway.transaction_calls[1] == ("uid-main", date(2026, 9, 28))


def test_pending_transaction_becomes_booked(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account()
    gateway.transactions["uid-main"] = [make_record("1", "-9.99", status="PDNG")]
    sync(uow, gateway).sync()

    gateway.transactions["uid-main"] = [make_record("1", "-9.99")]
    [result] = sync(uow, gateway).sync()

    assert result.inserted_count == 0
    assert [t.status for t in transactions_of(uow, account)] == [
        TransactionStatus.BOOKED
    ]


def test_stale_pending_transactions_are_removed(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-10"),
        make_record("P", "-5", status="PDNG", booking_date=None),
    ]
    sync(uow, gateway).sync()

    # The pending card payment was booked under a new reference
    gateway.transactions["uid-main"] = [make_record("1", "-10"), make_record("2", "-5")]
    sync(uow, gateway).sync()

    assert [t.entry_reference for t in transactions_of(uow, account)] == ["1", "2"]


def test_cancelled_and_rejected_transactions_are_skipped(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-1"),
        make_record("2", "-2", status="CNCL"),
        make_record("3", "-3", status="RJCT"),
    ]

    [result] = sync(uow, gateway).sync()

    assert (result.fetched_count, result.inserted_count) == (3, 1)


def test_expired_consent_fails_without_calling_the_bank(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account(valid_until=NOW - timedelta(minutes=1))

    [result] = sync(uow, gateway).sync()

    assert result.status == SyncStatus.FAILED
    assert result.error is not None and "expired" in result.error
    assert account.bank_session is not None
    assert account.bank_session.status == BankSessionStatus.EXPIRED
    assert gateway.transaction_calls == []


@pytest.mark.parametrize(
    ("revoked", "expected"),
    [(False, BankSessionStatus.EXPIRED), (True, BankSessionStatus.REVOKED)],
)
def test_lost_consent_is_invalidated(
    uow: InMemoryUnitOfWork,
    gateway: FakeGateway,
    revoked: bool,
    expected: BankSessionStatus,
) -> None:
    account = uow.add_account()
    gateway.error = FakeGatewayError("Session gone", consent_lost=True, revoked=revoked)

    [result] = sync(uow, gateway).sync()

    assert result.status == SyncStatus.FAILED
    assert result.error == "Session gone"
    assert account.bank_session is not None
    assert account.bank_session.status == expected


def test_failed_sync_keeps_no_partial_data(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    account = uow.add_account()
    gateway.transactions["uid-main"] = [
        make_record("1", "-1"),
        FakeGatewayError("WRONG_CONTINUATION_KEY"),
    ]

    [result] = sync(uow, gateway).sync()

    assert result.status == SyncStatus.FAILED
    assert result.error == "WRONG_CONTINUATION_KEY"
    assert transactions_of(uow, account) == []
    assert account.bank_session is not None
    assert account.bank_session.status == BankSessionStatus.ACTIVE
    [run] = uow.store.all(SyncRun)
    assert run.status == SyncStatus.FAILED


def test_unexpected_errors_are_recorded(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    uow.add_account()
    gateway.transactions["uid-main"] = [ValueError("boom")]

    [result] = sync(uow, gateway).sync()

    assert (result.status, result.error) == (SyncStatus.FAILED, "boom")


def test_only_accounts_with_active_consent_are_synced(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    main = uow.add_account()
    uow.add_account(
        uid="uid-old", identification_hash="hash-old", status=BankSessionStatus.REVOKED
    )
    gateway.transactions["uid-main"] = [make_record("1", "-1")]

    results = sync(uow, gateway).sync()

    assert [(r.account_id, r.status, r.inserted_count) for r in results] == [
        (main.id, SyncStatus.SUCCESS, 1)
    ]
    assert [uid for uid, _ in gateway.transaction_calls] == ["uid-main"]


def test_sync_requires_a_consent(uow: InMemoryUnitOfWork, gateway: FakeGateway) -> None:
    with pytest.raises(ConsentRequiredError):
        sync(uow, gateway).sync()
    with pytest.raises(ConsentRequiredError):
        sync(uow, gateway).ensure_can_start()

    uow.add_account(valid_until=NOW - timedelta(days=1))
    with pytest.raises(ConsentRequiredError):
        sync(uow, gateway).ensure_can_start()


def test_only_one_sync_at_a_time(uow: InMemoryUnitOfWork, gateway: FakeGateway) -> None:
    uow.add_account()
    use_case = sync(uow, gateway)

    with sync_module._sync_lock:  # pyright: ignore[reportPrivateUsage]
        assert use_case.is_running()
        with pytest.raises(SyncAlreadyRunningError):
            use_case.sync()
        with pytest.raises(SyncAlreadyRunningError):
            use_case.ensure_can_start()
        use_case.sync_in_background()

    assert not use_case.is_running()
    assert uow.store.all(SyncRun) == []
    use_case.ensure_can_start()


def test_sync_in_background_never_raises(
    uow: InMemoryUnitOfWork, gateway: FakeGateway, caplog: pytest.LogCaptureFixture
) -> None:
    sync(uow, gateway).sync_in_background()

    assert "Synchronization skipped" in caplog.text


def test_upsert_without_stale_removal_keeps_pending(
    uow: InMemoryUnitOfWork,
) -> None:
    account = uow.add_account()
    with uow:
        upsert_transactions(uow, account, [make_record("P", "-1", status="PDNG")])
        stats = upsert_transactions(uow, account, [make_record("1", "-2")])
        uow.commit()

    assert (stats.inserted, stats.removed) == (1, 0)
    assert len(transactions_of(uow, account)) == 2


def test_upsert_counts_updates_and_duplicates(uow: InMemoryUnitOfWork) -> None:
    account = uow.add_account()
    with uow:
        upsert_transactions(uow, account, [make_record("1", "-1", status="PDNG")])
        stats = upsert_transactions(
            uow,
            account,
            [make_record("1", "-1"), make_record("2", "-2"), make_record("2", "-2")],
        )

    assert (stats.fetched, stats.inserted, stats.updated) == (3, 1, 1)


@pytest.mark.parametrize(
    ("last_success", "expected"),
    [
        (None, True),
        (NOW - timedelta(hours=25), True),
        (NOW - timedelta(hours=1), False),
    ],
)
def test_check_sync_catch_up(
    uow: InMemoryUnitOfWork, last_success: datetime | None, expected: bool
) -> None:
    account = uow.add_account()
    if last_success is not None:
        run = SyncRun.start(account.id, last_success)
        run.succeed(fetched=0, inserted=0, now=last_success)
        uow.sync_runs.add(run)
        failed = SyncRun.start(account.id, NOW)
        failed.fail("x", NOW)
        uow.sync_runs.add(failed)
        uow.store.commit()

    assert (
        AccountUseCases(
            uow, consent_warning_days=7, clock=lambda: NOW
        ).needs_sync_catch_up()
        is expected
    )
