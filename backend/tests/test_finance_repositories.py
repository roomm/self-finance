"""SQLAlchemy repositories for searches, reports, budgets, goals and AI settings."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.application.ports.repositories import TransactionQuery, TransactionText
from bank_poc.domain.balances import BalanceEntry
from bank_poc.domain.banking import Account, Transaction, TransactionStatus
from bank_poc.domain.budgeting import Budget, Goal
from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    RuleField,
    RuleMatchType,
    TransactionCategory,
)
from bank_poc.domain.reports import LedgerEntry
from bank_poc.domain.settings import AIProvider, AISettings
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork


@dataclass
class Seed:
    accounts: list[Account]
    categories: dict[str, Category]
    transactions: dict[str, Transaction]


@pytest.fixture
def uow(session_factory: sessionmaker[Session]) -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork(session_factory)


def transaction(
    account: Account,
    name: str,
    amount: str,
    booking_date: date | None,
    description: str,
    *,
    counterparty: str | None = None,
    value_date: date | None = None,
) -> Transaction:
    return Transaction(
        account_id=account.id,
        dedup_hash=f"hash-{name}",
        status=TransactionStatus.BOOKED if booking_date else TransactionStatus.PENDING,
        amount=Decimal(amount),
        currency="EUR",
        raw={},
        booking_date=booking_date,
        value_date=value_date,
        description=description,
        counterparty=counterparty,
    )


@pytest.fixture
def seed(uow: SqlAlchemyUnitOfWork) -> Seed:
    with uow:
        accounts = [
            Account(identification_hash=f"hash-{n}", uid=f"uid-{n}", currency="EUR")
            for n in ("a", "b")
        ]
        for account in accounts:
            uow.accounts.add(account)
        food = Category.create("Comida test", kind=CategoryKind.EXPENSE)
        market = Category.create("Súper test", parent=food)
        for category in (food, market):
            uow.categories.add(category)
        uow.commit()

        a, b = accounts
        rows = {
            "market": transaction(
                a, "market", "-45.20", date(2026, 3, 2), "MERCADONA 50% DTO"
            ),
            "cafe": transaction(
                a,
                "cafe",
                "-3.50",
                date(2026, 3, 10),
                "TPV CAFÉ",
                counterparty="Cafetería Ñandú",
            ),
            "salary": transaction(b, "salary", "2000.00", date(2026, 2, 28), "NOMINA"),
            # Pending: counts on its value date
            "pending": transaction(
                a, "pending", "-9.99", None, "AMAZON_EU", value_date=date(2026, 3, 12)
            ),
        }
        for row in rows.values():
            uow.transactions.add(row)
        uow.commit()
        uow.transaction_categories.add(
            TransactionCategory.manual(rows["market"].id, market.id)
        )
        uow.transaction_categories.add(
            TransactionCategory.by_ai(rows["cafe"].id, food.id, 0.5)
        )
        uow.commit()
    return Seed(accounts, {"food": food, "market": market}, rows)


def search(uow: SqlAlchemyUnitOfWork, seed: Seed, query: TransactionQuery) -> list[str]:
    names = {t.id: name for name, t in seed.transactions.items()}
    found = uow.transactions.search(query, limit=None)
    assert uow.transactions.count(query) == len(found)
    return [names[t.id] for t in found]


def test_search_newest_first_with_pagination(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    query = TransactionQuery()

    with uow:
        page = uow.transactions.search(query, limit=2, offset=1)
        everything = search(uow, seed, query)

    assert everything == ["pending", "cafe", "market", "salary"]
    assert [t.id for t in page] == [
        seed.transactions["cafe"].id,
        seed.transactions["market"].id,
    ]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (TransactionQuery(date_from=date(2026, 3, 10)), ["pending", "cafe"]),
        (TransactionQuery(date_to=date(2026, 3, 2)), ["market", "salary"]),
        (TransactionQuery(uncategorized=True), ["pending", "salary"]),
        (TransactionQuery(min_amount=Decimal("-9.99")), ["pending", "cafe", "salary"]),
        (TransactionQuery(max_amount=Decimal("-9.99")), ["pending", "market"]),
        (TransactionQuery(text="mercadona"), ["market"]),
        # Unicode case-insensitive, also in the counterparty
        (TransactionQuery(text="cafetería ñandú"), ["cafe"]),
        (TransactionQuery(text="café"), ["cafe"]),
        # Accents in the filter are optional in the text
        (TransactionQuery(text="nómina"), ["salary"]),
        # LIKE wildcards are literal
        (TransactionQuery(text="50%"), ["market"]),
        (TransactionQuery(text="%"), ["market"]),
        (TransactionQuery(text="_"), ["pending"]),
    ],
)
def test_search_filters(
    uow: SqlAlchemyUnitOfWork, seed: Seed, query: TransactionQuery, expected: list[str]
) -> None:
    with uow:
        assert search(uow, seed, query) == expected


def test_search_by_account_and_categories(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    food, market = seed.categories["food"], seed.categories["market"]

    with uow:
        by_account = search(uow, seed, TransactionQuery(account_id=seed.accounts[1].id))
        by_category = search(
            uow, seed, TransactionQuery(category_ids=frozenset({food.id, market.id}))
        )
        by_market = search(
            uow, seed, TransactionQuery(category_ids=frozenset({market.id}))
        )

    assert by_account == ["salary"]
    assert by_category == ["cafe", "market"]
    assert by_market == ["market"]


def test_ledger(uow: SqlAlchemyUnitOfWork, seed: Seed) -> None:
    food, market = seed.categories["food"], seed.categories["market"]

    with uow:
        march = uow.transactions.ledger(date(2026, 3, 1), date(2026, 3, 31))
        account_b = uow.transactions.ledger(
            date(2026, 1, 1), date(2026, 12, 31), account_id=seed.accounts[1].id
        )

    assert sorted(march, key=lambda e: e.day) == [
        LedgerEntry(date(2026, 3, 2), Decimal("-45.20"), market.id),
        LedgerEntry(date(2026, 3, 10), Decimal("-3.50"), food.id),
        LedgerEntry(date(2026, 3, 12), Decimal("-9.99"), None),
    ]
    assert account_b == [LedgerEntry(date(2026, 2, 28), Decimal("2000.00"), None)]


def test_balance_history(uow: SqlAlchemyUnitOfWork, seed: Seed) -> None:
    a = seed.accounts[0]
    day = date(2026, 3, 20)
    with uow:
        # Stored newest first, as the bank returns them
        for name, ref, amount in [
            ("late", "20260320180000S1", "-2.00"),
            ("early", "20260320090000S1", "-1.00"),
            ("no-ref-b", None, "-4.00"),
            ("no-ref-a", None, "-3.00"),
        ]:
            row = transaction(a, name, amount, day, name)
            row.entry_reference = ref
            row.balance_after = Decimal("100.00") if name == "late" else None
            uow.transactions.add(row)
        uow.transactions.add(transaction(a, "after", "-5.00", date(2026, 3, 21), ""))
        uow.commit()

        history = uow.transactions.balance_history()

    # Pending transactions are not included
    assert [(e.day, e.amount) for e in history][:3] == [
        (date(2026, 2, 28), Decimal("2000.00")),
        (date(2026, 3, 2), Decimal("-45.20")),
        (date(2026, 3, 10), Decimal("-3.50")),
    ]
    same_day = [e for e in history if e.day == day]
    references = [e.amount for e in same_day if e.amount > Decimal("-3.00")]
    assert references == [Decimal("-1.00"), Decimal("-2.00")]
    assert same_day[-1] == BalanceEntry(a.id, day, Decimal("-2.00"), Decimal("100.00"))
    assert len(same_day) == 4
    assert history[-1] == BalanceEntry(a.id, date(2026, 3, 21), Decimal("-5.00"), None)


def test_reports_leave_out_ignored_accounts(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    a, b = seed.accounts
    year = (date(2026, 1, 1), date(2026, 12, 31))
    with uow:
        account = uow.accounts.get(b.id)
        assert account is not None
        account.ignored = True
        uow.commit()

    with uow:
        stored = uow.accounts.get(b.id)
        everything = uow.transactions.ledger(*year)
        only_b = uow.transactions.ledger(*year, account_id=b.id)
        history = uow.transactions.balance_history()
        missing = uow.accounts.get(b.id + 100)

    assert stored is not None and stored.ignored
    assert len(everything) == 3
    assert Decimal("2000.00") not in [e.amount for e in everything]
    # Unless asked for explicitly
    assert only_b == [LedgerEntry(date(2026, 2, 28), Decimal("2000.00"), None)]
    assert {e.account_id for e in history} == {a.id}
    assert missing is None


def test_list_texts(uow: SqlAlchemyUnitOfWork, seed: Seed) -> None:
    cafe = seed.transactions["cafe"]

    with uow:
        texts = uow.transactions.list_texts()

    assert len(texts) == 4
    assert texts[1] == TransactionText(cafe.id, "TPV CAFÉ", "Cafetería Ñandú")


def test_assignments_by_transactions_category_and_rule(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    market, cafe, pending = (
        seed.transactions[name].id for name in ("market", "cafe", "pending")
    )
    food = seed.categories["food"]

    with uow:
        rule = CategoryRule.create(
            category_id=food.id,
            field=RuleField.DESCRIPTION,
            match_type=RuleMatchType.CONTAINS,
            pattern="AMAZON",
        )
        uow.category_rules.add(rule)
        uow.transaction_categories.add(TransactionCategory.by_rule(pending, rule))
        uow.commit()

    with uow:
        found = uow.transaction_categories.get_many([market, cafe, pending, 999])
        by_food = uow.transaction_categories.list_by_category(food.id)
        by_rule = uow.transaction_categories.list_by_rule(rule.id)
        assert uow.category_rules.get(rule.id) is not None
        assert [r.id for r in uow.category_rules.list_by_category(food.id)] == [rule.id]

    assert sorted(found) == sorted([market, cafe, pending])
    assert sorted(a.transaction_id for a in by_food) == sorted([cafe, pending])
    assert [a.transaction_id for a in by_rule] == [pending]
    assert by_rule[0].rule is not None and by_rule[0].rule.id == rule.id


def test_deleting_a_rule_keeps_its_assignments(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    pending = seed.transactions["pending"].id
    with uow:
        rule = CategoryRule.create(
            category_id=seed.categories["food"].id,
            field=RuleField.DESCRIPTION,
            match_type=RuleMatchType.CONTAINS,
            pattern="AMAZON",
        )
        uow.category_rules.add(rule)
        uow.transaction_categories.add(TransactionCategory.by_rule(pending, rule))
        uow.commit()

    with uow:
        found = uow.category_rules.get(rule.id)
        assert found is not None
        uow.category_rules.delete(found)
        uow.commit()

    with uow:
        assignment = uow.transaction_categories.get(pending)
        assert uow.category_rules.get(rule.id) is None
    assert assignment is not None
    assert (assignment.category_id, assignment.rule) == (
        seed.categories["food"].id,
        None,
    )


def test_deleting_a_category_deletes_its_rules_and_budgets(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    with uow:
        category = Category.create("Borrar test", kind=CategoryKind.EXPENSE)
        uow.categories.add(category)
        uow.commit()
        uow.category_rules.add(
            CategoryRule.create(
                category_id=category.id,
                field=RuleField.DESCRIPTION,
                match_type=RuleMatchType.CONTAINS,
                pattern="X",
            )
        )
        uow.budgets.add(
            Budget.create(
                category_id=category.id,
                start_month=date(2026, 1, 1),
                limit_amount=Decimal(10),
            )
        )
        uow.commit()

    with uow:
        found = uow.categories.get(category.id)
        assert found is not None
        uow.categories.delete(found)
        uow.commit()

    with uow:
        assert uow.categories.get(category.id) is None
        assert uow.category_rules.list_by_category(category.id) == []
        assert uow.budgets.list_all() == []


def test_budgets_round_trip(uow: SqlAlchemyUnitOfWork, seed: Seed) -> None:
    food, market = seed.categories["food"], seed.categories["market"]
    with uow:
        later = Budget.create(
            category_id=food.id,
            start_month=date(2026, 2, 1),
            limit_amount=Decimal("300.50"),
        )
        first = Budget.create(
            category_id=food.id, start_month=date(2026, 1, 1), limit_amount=Decimal(250)
        )
        other = Budget.create(
            category_id=market.id,
            start_month=date(2026, 1, 1),
            limit_amount=Decimal(100),
        )
        for budget in (later, first, other):
            uow.budgets.add(budget)
        uow.commit()

    with uow:
        listed = uow.budgets.list_all()
        found = uow.budgets.get(later.id)
        assert found is not None
        found.update(
            category_id=food.id,
            start_month=date(2026, 3, 1),
            limit_amount=Decimal("1.25"),
        )
        uow.commit()

    with uow:
        changed = uow.budgets.get(later.id)
        assert changed is not None
        uow.budgets.delete(changed)
        uow.commit()
        assert uow.budgets.get(later.id) is None

    # By category, then start month
    assert [b.id for b in listed] == [first.id, later.id, other.id]
    assert (changed.start_month, changed.limit_amount) == (
        date(2026, 3, 1),
        Decimal("1.25"),
    )


def test_budget_is_unique_per_category_and_start_month(
    uow: SqlAlchemyUnitOfWork, seed: Seed
) -> None:
    def budget() -> Budget:
        return Budget.create(
            category_id=seed.categories["food"].id,
            start_month=date(2026, 1, 1),
            limit_amount=Decimal(1),
        )

    with uow:
        uow.budgets.add(budget())
        uow.commit()
        uow.budgets.add(budget())
        with pytest.raises(IntegrityError):
            uow.commit()


def test_goals_round_trip(uow: SqlAlchemyUnitOfWork) -> None:
    with uow:
        car = Goal.create(name="Coche", target_amount=Decimal("9000"))
        trip = Goal.create(
            name="Viaje",
            target_amount=Decimal("1500.00"),
            target_date=date(2026, 8, 1),
            current_amount=Decimal("100.10"),
        )
        uow.goals.add(car)
        uow.goals.add(trip)
        uow.commit()

    with uow:
        found = uow.goals.get(trip.id)
        assert found is not None
        found.contribute(Decimal("0.90"))
        uow.commit()

    with uow:
        listed = uow.goals.list_all()
        saved = uow.goals.get(trip.id)
        assert saved is not None
        uow.goals.delete(saved)
        uow.commit()
        remaining = uow.goals.list_all()

    assert [g.name for g in listed] == ["Coche", "Viaje"]
    assert (saved.current_amount, saved.target_date) == (
        Decimal("101.00"),
        date(2026, 8, 1),
    )
    assert [g.id for g in remaining] == [car.id]


def test_ai_settings_round_trip(uow: SqlAlchemyUnitOfWork) -> None:
    with uow:
        assert uow.ai_settings.get() is None
        uow.ai_settings.add(
            AISettings(
                llm_provider=AIProvider.LLAMACPP,
                confidence_threshold=Decimal("0.650"),
            )
        )
        uow.commit()

    with uow:
        found = uow.ai_settings.get()
        assert found is not None
        found.update(
            llm_provider=None,
            openrouter_model="openai/gpt-4o",
            llamacpp_model=None,
            confidence_threshold=None,
        )
        uow.commit()

    with uow:
        saved = uow.ai_settings.get()

    assert saved is not None
    assert (saved.llm_provider, saved.openrouter_model, saved.confidence_threshold) == (
        None,
        "openai/gpt-4o",
        None,
    )


def test_ai_settings_have_a_single_row(uow: SqlAlchemyUnitOfWork) -> None:
    with uow:
        uow.ai_settings.add(AISettings(llm_provider=AIProvider.NONE))
        uow.commit()
        uow.ai_settings.add(AISettings(llm_provider=AIProvider.OPENROUTER))
        with pytest.raises(IntegrityError):
            uow.commit()
