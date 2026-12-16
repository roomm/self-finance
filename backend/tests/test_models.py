from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from bank_poc.models import (
    Account,
    BankSession,
    BankSessionStatus,
    Budget,
    Category,
    CategoryKind,
    CategorySource,
    Goal,
    SyncRun,
    SyncStatus,
    Transaction,
    TransactionCategory,
    TransactionStatus,
)


def make_account(session: Session, suffix: str = "1") -> Account:
    bank_session = BankSession(
        session_id=f"session-{suffix}",
        aspsp_name="Banco Sabadell",
        aspsp_country="ES",
        valid_until=datetime.now(UTC) + timedelta(days=180),
    )
    account = Account(
        identification_hash=f"hash-{suffix}",
        uid=f"uid-{suffix}",
        currency="EUR",
        bank_session=bank_session,
    )
    session.add(account)
    session.flush()
    return account


def make_transaction(
    account: Account, dedup_hash: str = "a" * 64, amount: str = "-12.34"
) -> Transaction:
    return Transaction(
        account=account,
        dedup_hash=dedup_hash,
        entry_reference="ref-1",
        status=TransactionStatus.BOOKED,
        booking_date=date(2026, 12, 1),
        amount=Decimal(amount),
        currency="EUR",
        description="MERCADONA VALENCIA",
        raw={"transaction_amount": {"amount": "12.34", "currency": "EUR"}},
    )


def get_category(session: Session, name: str) -> Category:
    return session.scalars(select(Category).where(Category.name == name)).one()


def test_default_categories_are_seeded(db_session: Session) -> None:
    top_level = db_session.scalars(
        select(Category).where(Category.parent_id.is_(None))
    ).all()
    names = {c.name for c in top_level}

    assert {"Ingresos", "Vivienda", "Alimentación", "Transferencias"} <= names
    assert get_category(db_session, "Supermercado").parent == get_category(
        db_session, "Alimentación"
    )
    for parent in top_level:
        assert parent.children
        assert all(child.kind == parent.kind for child in parent.children)
    assert get_category(db_session, "Nómina").kind == CategoryKind.INCOME


def test_server_defaults_are_applied(db_session: Session) -> None:
    account = make_account(db_session)
    run = SyncRun(account_id=account.id)
    goal = Goal(name="Fondo de emergencia", target_amount=Decimal("6000"))
    db_session.add_all([run, goal])
    db_session.flush()
    db_session.refresh(run)
    assert account.bank_session is not None
    db_session.refresh(account.bank_session)

    assert run.status == SyncStatus.RUNNING
    assert run.fetched_count == 0
    assert run.started_at is not None
    assert goal.current_amount == Decimal("0")
    assert account.bank_session.status == BankSessionStatus.ACTIVE


def test_top_level_category_names_are_unique(db_session: Session) -> None:
    db_session.add(Category(name="Ingresos", kind=CategoryKind.INCOME))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_same_child_name_allowed_under_different_parents(db_session: Session) -> None:
    for parent_name in ("Vivienda", "Transporte"):
        db_session.add(
            Category(
                name="Varios",
                kind=CategoryKind.EXPENSE,
                parent=get_category(db_session, parent_name),
            )
        )

    db_session.flush()


def test_transaction_roundtrip(db_session: Session) -> None:
    account = make_account(db_session)
    db_session.add(make_transaction(account))
    db_session.flush()
    db_session.expire_all()

    tx = db_session.scalars(select(Transaction)).one()
    assert tx.amount == Decimal("-12.34")
    assert tx.status == TransactionStatus.BOOKED
    assert tx.raw["transaction_amount"]["currency"] == "EUR"
    assert tx.account.uid == account.uid


def test_transaction_dedup_hash_is_unique(db_session: Session) -> None:
    account = make_account(db_session)
    db_session.add_all([make_transaction(account), make_transaction(account)])

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_transaction_removes_its_category(db_session: Session) -> None:
    account = make_account(db_session)
    tx = make_transaction(account)
    db_session.add(tx)
    db_session.flush()
    db_session.add(
        TransactionCategory(
            transaction_id=tx.id,
            category_id=get_category(db_session, "Supermercado").id,
            source=CategorySource.AI,
            confidence=Decimal("0.92"),
        )
    )
    db_session.flush()

    db_session.delete(tx)
    db_session.flush()

    assert db_session.scalars(select(TransactionCategory)).all() == []


def test_confidence_must_be_between_0_and_1(db_session: Session) -> None:
    account = make_account(db_session)
    tx = make_transaction(account)
    db_session.add(tx)
    db_session.flush()
    db_session.add(
        TransactionCategory(
            transaction_id=tx.id,
            category_id=get_category(db_session, "Supermercado").id,
            source=CategorySource.AI,
            confidence=Decimal("1.5"),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_budget_month_must_be_first_day(db_session: Session) -> None:
    db_session.add(
        Budget(
            category=get_category(db_session, "Restaurantes"),
            month=date(2026, 12, 15),
            limit_amount=Decimal("150"),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_budget_is_unique_per_category_and_month(db_session: Session) -> None:
    category = get_category(db_session, "Restaurantes")
    db_session.add_all(
        [
            Budget(
                category=category, month=date(2026, 12, 1), limit_amount=Decimal("1")
            ),
            Budget(
                category=category, month=date(2026, 12, 1), limit_amount=Decimal("2")
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_datetimes_are_returned_as_utc(db_session: Session) -> None:
    account = make_account(db_session)
    bank_session = account.bank_session
    assert bank_session is not None
    madrid = timezone(timedelta(hours=1))
    bank_session.valid_until = datetime(2027, 6, 1, 12, 0, tzinfo=madrid)
    db_session.flush()
    db_session.expire_all()

    loaded = db_session.get(BankSession, bank_session.id)
    assert loaded is not None
    assert loaded.valid_until == datetime(2027, 6, 1, 11, 0, tzinfo=UTC)
    assert loaded.valid_until.tzinfo == UTC
    assert loaded.created_at.tzinfo == UTC
    assert loaded.valid_until > datetime.now(UTC)


def test_naive_datetimes_are_rejected(db_session: Session) -> None:
    db_session.add(
        BankSession(
            session_id="naive",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=datetime(2027, 1, 1),  # noqa: DTZ001
        )
    )

    with pytest.raises(StatementError, match="Naive datetimes"):
        db_session.flush()
