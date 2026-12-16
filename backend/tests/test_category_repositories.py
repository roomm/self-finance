"""SQLAlchemy repositories for categories, rules and assignments."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.domain.banking import Account, Transaction, TransactionStatus
from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    TransactionCategory,
)
from bank_poc.infrastructure.persistence import repositories
from bank_poc.infrastructure.persistence.mappers import EntityTracker
from bank_poc.infrastructure.persistence.models import (
    CategoryModel,
    TransactionCategoryModel,
)
from bank_poc.infrastructure.persistence.repositories import (
    SqlAlchemyCategoryRepository,
    SqlAlchemyCategoryRuleRepository,
    SqlAlchemyTransactionCategoryRepository,
    SqlAlchemyTransactionRepository,
)
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from tests.test_repositories import make_account

THRESHOLD = Decimal("0.8")


@pytest.fixture
def tracker(db_session: Session) -> EntityTracker:
    return EntityTracker(db_session)


def new_transaction(
    account: Account, description: str, booking_date: date | None = date(2026, 12, 1)
) -> Transaction:
    return Transaction(
        account_id=account.id,
        dedup_hash=f"hash-{description}",
        status=TransactionStatus.BOOKED,
        amount=Decimal("-1"),
        currency="EUR",
        raw={},
        booking_date=booking_date,
        description=description,
    )


def add_transaction(
    tracker: EntityTracker,
    account: Account,
    description: str,
    booking_date: date | None = date(2026, 12, 1),
) -> Transaction:
    transaction = new_transaction(account, description, booking_date)
    tracker.add(transaction)
    tracker.flush()
    return transaction


def add_category(tracker: EntityTracker) -> Category:
    category = Category("Test", CategoryKind.EXPENSE)
    tracker.add(category)
    tracker.flush()
    return category


def new_rule(category: Category, pattern: str, priority: int = 100) -> CategoryRule:
    return CategoryRule.create(
        category_id=category.id,
        field=RuleField.DESCRIPTION,
        match_type=RuleMatchType.CONTAINS,
        pattern=pattern,
        priority=priority,
    )


def test_categories_are_seeded_and_parents_are_saved(
    tracker: EntityTracker, db_session: Session
) -> None:
    repo = SqlAlchemyCategoryRepository(tracker)
    seeded = repo.list_all()
    parent = Category("Test", CategoryKind.EXPENSE)
    child = Category("Child", CategoryKind.EXPENSE, parent=parent)
    repo.add(child)
    tracker.flush()

    assert {"Alimentación", "Vivienda"} <= {c.name for c in seeded}
    assert repo.get(child.id) is child
    assert repo.get(999_999) is None
    loaded = repo.list_all()
    assert [c.id for c in loaded] == sorted(c.id for c in loaded)
    assert loaded[-1] is child
    model = db_session.get(CategoryModel, child.id)
    assert model is not None
    assert model.parent_id == parent.id


def test_category_parents_load_as_entities(
    tracker: EntityTracker, db_session: Session
) -> None:
    market = db_session.scalars(
        select(CategoryModel).where(
            CategoryModel.name == "Supermercado", CategoryModel.parent_id.is_not(None)
        )
    ).first()
    assert market is not None

    category = SqlAlchemyCategoryRepository(tracker).get(market.id)

    assert category is not None
    assert category.parent is not None
    assert category.path == "Alimentación > Supermercado"


def test_active_rules_are_ordered(tracker: EntityTracker) -> None:
    category = add_category(tracker)
    repo = SqlAlchemyCategoryRuleRepository(tracker)
    late = new_rule(category, "LATE", priority=10_000)
    first = new_rule(category, "FIRST", priority=0)
    inactive = new_rule(category, "OFF", priority=0)
    inactive.is_active = False
    for rule in (late, first, inactive):
        repo.add(rule)

    rules = repo.list_active()

    assert rules[0] is first
    assert rules[-1] is late
    assert inactive not in rules
    assert [(r.priority, r.id) for r in rules] == sorted(
        (r.priority, r.id) for r in rules
    )


def test_list_uncategorized(
    tracker: EntityTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = SqlAlchemyTransactionRepository(tracker)
    account = make_account(tracker)
    category = add_category(tracker)
    old = add_transaction(tracker, account, "old", date(2026, 1, 1))
    new = add_transaction(tracker, account, "new", date(2026, 12, 1))
    pending = add_transaction(tracker, account, "pending", None)
    done = add_transaction(tracker, account, "done", date(2026, 12, 2))
    SqlAlchemyTransactionCategoryRepository(tracker).add(
        TransactionCategory.manual(done.id, category.id)
    )
    monkeypatch.setattr(repositories, "LOOKUP_CHUNK", 1)

    assert repo.list_uncategorized() == [pending, new, old]
    assert repo.list_uncategorized(limit=2) == [pending, new]
    assert repo.list_uncategorized(ids=[old.id, done.id, new.id, old.id]) == [
        new,
        old,
    ]
    assert repo.list_uncategorized(ids=[old.id, new.id], limit=1) == [new]
    assert repo.list_uncategorized(ids=[]) == []
    assert repo.get(done.id) is done
    assert repo.get(999_999) is None
    assert repo.get_many([old.id, new.id, old.id, 999_999]) == {
        old.id: old,
        new.id: new,
    }


def test_assignments_store_rules_and_review_state(
    tracker: EntityTracker, db_session: Session
) -> None:
    account = make_account(tracker)
    category = add_category(tracker)
    rule = new_rule(category, "RULE")
    repo = SqlAlchemyTransactionCategoryRepository(tracker)
    transactions = {
        name: add_transaction(tracker, account, name, booking_date)
        for name, booking_date in [
            ("by-rule", date(2026, 12, 1)),
            ("low-old", date(2026, 11, 1)),
            ("low-new", date(2026, 12, 1)),
            ("low-pending", None),
            ("high", date(2026, 12, 1)),
            ("confirmed", date(2026, 12, 1)),
            ("manual", date(2026, 12, 1)),
        ]
    }

    def ai(name: str, confidence: str) -> TransactionCategory:
        assignment = TransactionCategory.by_ai(
            transactions[name].id, category.id, Decimal(confidence)
        )
        repo.add(assignment)
        return assignment

    repo.add(TransactionCategory.by_rule(transactions["by-rule"].id, rule))
    low = [ai("low-old", "0.1"), ai("low-new", "0.5"), ai("low-pending", "0.799")]
    high = ai("high", "0.8")
    ai("confirmed", "0.2").confirm()
    repo.add(TransactionCategory.manual(transactions["manual"].id, category.id))
    tracker.flush()

    by_rule_model = db_session.get(TransactionCategoryModel, transactions["by-rule"].id)
    assert by_rule_model is not None
    assert by_rule_model.rule_id == rule.id
    assert repo.get(transactions["by-rule"].id) is not None
    assert repo.get(999_999) is None

    assert repo.count_pending_review(THRESHOLD) == 3
    assert repo.pending_review(THRESHOLD, limit=2) == [low[2], low[1]]
    assert repo.pending_review(THRESHOLD, limit=2, offset=2) == [low[0]]
    assert {id(a) for a in repo.list_unconfirmed_ai()} == {id(a) for a in [*low, high]}
    assert {a.transaction_id for a in repo.list_confirmed(10)} == {
        transactions["confirmed"].id,
        transactions["manual"].id,
    }
    assert len(repo.list_confirmed(1)) == 1


def test_assignment_rule_is_loaded(session_factory: sessionmaker[Session]) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = Account(identification_hash="hash-x", uid="uid-x", currency="EUR")
        category = Category("Test", CategoryKind.EXPENSE)
        uow.accounts.add(account)
        uow.categories.add(category)
        uow.commit()
        transaction = new_transaction(account, "RULE")
        uow.transactions.add(transaction)
        uow.commit()
        rule = new_rule(category, "RULE")
        uow.transaction_categories.add(
            TransactionCategory.by_rule(transaction.id, rule)
        )
        uow.commit()

    with uow:
        loaded = uow.transaction_categories.get(transaction.id)
        assert loaded is not None
        assert loaded.source == CategorySource.RULE
        assert loaded.rule is not None
        assert loaded.rule.id == rule.id
        assert loaded.rule.pattern == "RULE"
