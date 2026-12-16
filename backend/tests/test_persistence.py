"""Database schema: the ORM models, constraints and column types."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from bank_poc.domain.banking import BankSessionStatus, SyncStatus, TransactionStatus
from bank_poc.domain.categories import CategoryKind, CategorySource
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankSessionModel,
    BudgetModel,
    CategoryModel,
    GoalModel,
    SyncRunModel,
    TransactionCategoryModel,
    TransactionModel,
)


def make_account(session: Session, suffix: str = "1") -> AccountModel:
    account = AccountModel(
        identification_hash=f"hash-{suffix}",
        uid=f"uid-{suffix}",
        currency="EUR",
        bank_session=BankSessionModel(
            session_id=f"session-{suffix}",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=datetime.now(UTC) + timedelta(days=180),
        ),
    )
    session.add(account)
    session.flush()
    return account


def make_transaction(
    account: AccountModel, dedup_hash: str = "a" * 64
) -> TransactionModel:
    return TransactionModel(
        account_id=account.id,
        dedup_hash=dedup_hash,
        entry_reference="ref-1",
        status=TransactionStatus.BOOKED,
        booking_date=date(2026, 12, 1),
        amount=Decimal("-12.34"),
        currency="EUR",
        description="MERCADONA VALENCIA",
        raw={"transaction_amount": {"amount": "12.34", "currency": "EUR"}},
    )


def get_category(session: Session, name: str) -> CategoryModel:
    return session.scalars(
        select(CategoryModel).where(CategoryModel.name == name)
    ).one()


def test_default_categories_are_seeded(db_session: Session) -> None:
    top_level = db_session.scalars(
        select(CategoryModel).where(CategoryModel.parent_id.is_(None))
    ).all()
    names = {c.name for c in top_level}

    assert {"Ingresos", "Vivienda", "Alimentación", "Transferencias"} <= names
    assert get_category(db_session, "Supermercado").parent is get_category(
        db_session, "Alimentación"
    )
    for parent in top_level:
        assert parent.children
        assert all(child.kind == parent.kind for child in parent.children)
    assert get_category(db_session, "Nómina").kind == CategoryKind.INCOME


def test_server_defaults_are_applied(db_session: Session) -> None:
    account = make_account(db_session)
    run = SyncRunModel(account_id=account.id)
    goal = GoalModel(name="Fondo de emergencia", target_amount=Decimal("6000"))
    db_session.add_all([run, goal])
    db_session.flush()
    db_session.expire_all()

    assert run.status == SyncStatus.RUNNING
    assert run.fetched_count == 0
    assert run.started_at is not None
    assert goal.current_amount == Decimal("0")
    assert account.bank_session is not None
    assert account.bank_session.status == BankSessionStatus.ACTIVE
    assert account.created_at is not None and account.updated_at is not None


def test_top_level_category_names_are_unique(db_session: Session) -> None:
    db_session.add(CategoryModel(name="Ingresos", kind=CategoryKind.INCOME))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_same_child_name_allowed_under_different_parents(db_session: Session) -> None:
    for parent_name in ("Vivienda", "Transporte"):
        db_session.add(
            CategoryModel(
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

    tx = db_session.scalars(select(TransactionModel)).one()
    assert tx.amount == Decimal("-12.34")
    assert tx.status == TransactionStatus.BOOKED
    assert tx.raw["transaction_amount"]["currency"] == "EUR"
    assert tx.account_id == account.id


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
        TransactionCategoryModel(
            transaction_id=tx.id,
            category_id=get_category(db_session, "Supermercado").id,
            source=CategorySource.AI,
            confidence=Decimal("0.92"),
        )
    )
    db_session.flush()

    db_session.delete(tx)
    db_session.flush()

    assert db_session.scalars(select(TransactionCategoryModel)).all() == []


def test_confidence_must_be_between_0_and_1(db_session: Session) -> None:
    account = make_account(db_session)
    tx = make_transaction(account)
    db_session.add(tx)
    db_session.flush()
    db_session.add(
        TransactionCategoryModel(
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
        BudgetModel(
            category_id=get_category(db_session, "Restaurantes").id,
            start_month=date(2026, 12, 15),
            limit_amount=Decimal("150"),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_budget_is_unique_per_category_and_month(db_session: Session) -> None:
    category_id = get_category(db_session, "Restaurantes").id
    db_session.add_all(
        [
            BudgetModel(
                category_id=category_id,
                start_month=date(2026, 12, 1),
                limit_amount=Decimal(amount),
            )
            for amount in ("1", "2")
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

    loaded = db_session.get(BankSessionModel, bank_session.id)
    assert loaded is not None
    assert loaded.valid_until == datetime(2027, 6, 1, 11, 0, tzinfo=UTC)
    assert loaded.valid_until.tzinfo == UTC
    assert loaded.created_at.tzinfo == UTC


def test_naive_datetimes_are_rejected(db_session: Session) -> None:
    db_session.add(
        BankSessionModel(
            session_id="naive",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=datetime(2027, 1, 1),  # noqa: DTZ001
        )
    )

    with pytest.raises(StatementError, match="Naive datetimes"):
        db_session.flush()
