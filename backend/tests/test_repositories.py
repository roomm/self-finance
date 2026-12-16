"""SQLAlchemy repositories, entity tracking and unit of work."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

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
from bank_poc.infrastructure.persistence import repositories
from bank_poc.infrastructure.persistence.mappers import EntityTracker
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankSessionModel,
    SyncRunModel,
)
from bank_poc.infrastructure.persistence.repositories import (
    SqlAlchemyAccountRepository,
    SqlAlchemyBankAuthRequestRepository,
    SqlAlchemyBankSessionRepository,
    SqlAlchemySyncRunRepository,
    SqlAlchemyTransactionRepository,
)
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork

NOW = datetime.now(UTC)


@pytest.fixture
def tracker(db_session: Session) -> EntityTracker:
    return EntityTracker(db_session)


def new_account(
    suffix: str = "1",
    *,
    valid_until: datetime | None = None,
    status: BankSessionStatus = BankSessionStatus.ACTIVE,
) -> Account:
    return Account(
        identification_hash=f"hash-{suffix}",
        uid=f"uid-{suffix}",
        currency="EUR",
        iban=f"ES00{suffix}",
        bank_session=BankSession(
            session_id=f"session-{suffix}",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=valid_until or NOW + timedelta(days=30),
            status=status,
        ),
    )


def make_account(
    tracker: EntityTracker,
    suffix: str = "1",
    *,
    valid_until: datetime | None = None,
    status: BankSessionStatus = BankSessionStatus.ACTIVE,
) -> Account:
    account = new_account(suffix, valid_until=valid_until, status=status)
    tracker.add(account)
    tracker.flush()
    return account


def make_transaction(
    account: Account,
    hash_: str,
    *,
    status: TransactionStatus = TransactionStatus.BOOKED,
    booking_date: date | None = date(2026, 12, 1),
) -> Transaction:
    return Transaction(
        account_id=account.id,
        dedup_hash=hash_,
        status=status,
        amount=Decimal("-1"),
        currency="EUR",
        raw={},
        booking_date=booking_date,
    )


def test_account_queries(tracker: EntityTracker) -> None:
    repo = SqlAlchemyAccountRepository(tracker)
    active = make_account(tracker, "1")
    make_account(tracker, "2", status=BankSessionStatus.REVOKED)
    outdated = make_account(tracker, "3", valid_until=NOW - timedelta(days=1))

    assert repo.get_by_uid("uid-1") is active
    assert repo.get_by_identification_hash("hash-3") is outdated
    assert repo.get_by_iban("ES002") is not None
    assert repo.get_by_uid("missing") is None
    assert [a.uid for a in repo.list_all()] == ["uid-1", "uid-2", "uid-3"]
    assert [a.uid for a in repo.list_with_active_consent()] == ["uid-1", "uid-3"]
    assert repo.has_usable_consent(NOW)
    assert not repo.has_usable_consent(NOW + timedelta(days=31))


def test_transaction_queries(
    tracker: EntityTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = SqlAlchemyTransactionRepository(tracker)
    account = make_account(tracker)
    other = make_account(tracker, "2")
    for tx in [
        make_transaction(account, "a", booking_date=date(2026, 11, 1)),
        make_transaction(account, "b", booking_date=date(2026, 12, 5)),
        make_transaction(account, "p1", status=TransactionStatus.PENDING),
        make_transaction(
            account,
            "p2",
            status=TransactionStatus.PENDING,
            booking_date=date(2026, 10, 1),
        ),
        make_transaction(
            account, "p3", status=TransactionStatus.PENDING, booking_date=None
        ),
        make_transaction(other, "c", booking_date=date(2027, 1, 1)),
    ]:
        repo.add(tx)
    monkeypatch.setattr(repositories, "LOOKUP_CHUNK", 2)

    assert set(repo.find_by_dedup_hashes(["a", "b", "c", "zz", "p1"])) == {
        "a",
        "b",
        "c",
        "p1",
    }
    assert repo.latest_booked_date(account.id) == date(2026, 12, 5)
    assert repo.latest_booked_date(999) is None
    assert {t.dedup_hash for t in repo.pending_for_account(account.id)} == {
        "p1",
        "p2",
        "p3",
    }
    assert {
        t.dedup_hash
        for t in repo.pending_for_account(account.id, since=date(2026, 11, 1))
    } == {"p1", "p3"}
    assert repo.count_by_account() == {account.id: 5, other.id: 1}

    repo.delete(repo.find_by_dedup_hashes(["a"])["a"])
    assert repo.count_by_account()[account.id] == 4


def test_bank_session_and_auth_request_queries(tracker: EntityTracker) -> None:
    sessions = SqlAlchemyBankSessionRepository(tracker)
    requests = SqlAlchemyBankAuthRequestRepository(tracker)
    assert sessions.latest() is None
    make_account(tracker, "1")
    second = make_account(tracker, "2").bank_session

    assert sessions.latest() is second
    assert sessions.get_by_session_id("session-1") is not None

    old = BankAuthRequest.new(
        aspsp_name="B", aspsp_country="ES", now=NOW - timedelta(hours=2)
    )
    new = BankAuthRequest.new(aspsp_name="B", aspsp_country="ES", now=NOW)
    requests.add(old)
    requests.add(new)
    requests.delete_created_before(NOW - timedelta(hours=1))

    assert requests.get_by_state(old.state) is None
    assert requests.get_by_state(new.state) is new


def test_sync_run_queries(tracker: EntityTracker) -> None:
    repo = SqlAlchemySyncRunRepository(tracker)
    account = make_account(tracker)
    assert repo.last_success_finished_at() is None
    runs = [SyncRun.start(account.id, NOW + timedelta(minutes=m)) for m in (1, 3, 2)]
    runs[0].succeed(fetched=1, inserted=1, now=NOW + timedelta(minutes=1))
    runs[1].fail("boom", NOW + timedelta(minutes=4))
    for run in runs:
        repo.add(run)

    assert repo.latest_for_account(account.id) is runs[1]
    assert repo.list_recent(2) == [runs[1], runs[2]]
    assert repo.last_success_finished_at() == NOW + timedelta(minutes=1)


def test_tracker_maps_entities_and_shares_references(
    tracker: EntityTracker, db_session: Session
) -> None:
    account = make_account(tracker)
    other = new_account("2")
    other.bank_session = account.bank_session
    # Referenced entities are persisted with the entity that references them
    tracker.add(other)
    tracker.flush()

    model = db_session.get(AccountModel, account.id)
    assert model is not None and model.bank_session is not None
    assert model.bank_session.session_id == "session-1"
    assert db_session.scalar(select(func.count(BankSessionModel.id))) == 1
    # Loaded in a fresh session: one entity per row, shared references
    fresh = EntityTracker(db_session)
    db_session.expunge_all()
    loaded = SqlAlchemyAccountRepository(fresh).list_all()
    assert loaded[0] is not account
    assert loaded[0].bank_session is loaded[1].bank_session
    assert isinstance(loaded[0].bank_session, BankSession)


def test_tracker_writes_entity_changes(
    tracker: EntityTracker, db_session: Session
) -> None:
    account = make_account(tracker)
    assert account.bank_session is not None
    account.bank_session.invalidate(revoked=True)
    account.name = "Cuenta nómina"
    run = SyncRun.start(account.id, NOW)
    SqlAlchemySyncRunRepository(tracker).add(run)
    run.fail("boom", NOW)
    tracker.flush()

    model = db_session.get(AccountModel, account.id)
    assert model is not None and model.bank_session is not None
    assert model.name == "Cuenta nómina"
    assert model.bank_session.status == BankSessionStatus.REVOKED
    run_model = db_session.get(SyncRunModel, run.id)
    assert run_model is not None and run_model.status == SyncStatus.FAILED


def test_unit_of_work_commits_and_discards(
    session_factory: sessionmaker[Session],
) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = new_account("1")
        uow.accounts.add(account)
        uow.commit()
    with uow:
        uow.accounts.add(new_account("2"))
        uow.rollback()
        uow.accounts.add(new_account("3"))
        # Not committed: discarded when the block ends

    # Entities are plain objects: usable after the block
    assert account.uid == "uid-1"
    assert account.bank_session is not None
    with uow:
        assert [a.uid for a in uow.accounts.list_all()] == ["uid-1"]


def test_unit_of_work_rollback_restores_entities(
    session_factory: sessionmaker[Session],
) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        uow.accounts.add(new_account("1"))
        uow.commit()
    with uow:
        account = uow.accounts.list_all()[0]
        assert account.bank_session is not None
        run = SyncRun.start(account.id, NOW)
        uow.sync_runs.add(run)
        uow.commit()
        account.name = "changed"
        account.bank_session.invalidate(revoked=False)
        run.succeed(fetched=5, inserted=5, now=NOW)
        added = SyncRun.start(account.id, NOW)
        uow.sync_runs.add(added)

        uow.rollback()

        assert account.name is None
        assert account.bank_session.status == BankSessionStatus.ACTIVE
        assert run.status == SyncStatus.RUNNING
        assert run.fetched_count == 0
        # Changes after the rollback are still tracked
        run.fail("boom", NOW)
        uow.commit()
    with uow:
        runs = uow.sync_runs.list_recent(10)
        assert [(r.id, r.status) for r in runs] == [(run.id, SyncStatus.FAILED)]
        assert uow.accounts.list_all()[0].name is None


def test_unit_of_work_is_not_reentrant(
    session_factory: sessionmaker[Session],
) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow, pytest.raises(RuntimeError, match="already active"):
        uow.__enter__()
    with pytest.raises(RuntimeError, match="not active"):
        uow.commit()
