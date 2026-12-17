"""Transactions, categories, rules, dashboard, budgets, goals and AI settings
use cases with in-memory adapters."""

from datetime import date
from decimal import Decimal

import pytest

from bank_poc.application.errors import (
    BudgetNotFoundError,
    CategoryInUseError,
    CategoryNotFoundError,
    DuplicateError,
    GoalNotFoundError,
    InvalidInputError,
    RuleNotFoundError,
)
from bank_poc.application.use_cases.accounts import AccountInput, AccountUseCases
from bank_poc.application.use_cases.ai_settings import (
    AISettingsInput,
    AISettingsUseCases,
)
from bank_poc.application.use_cases.budgets import BudgetInput, BudgetUseCases
from bank_poc.application.use_cases.categories import (
    CategoryChanges,
    CategoryUseCases,
)
from bank_poc.application.use_cases.dashboard import DashboardUseCases, MonthRange
from bank_poc.application.use_cases.goals import GoalInput, GoalUseCases
from bank_poc.application.use_cases.rules import RuleInput, RuleUseCases
from bank_poc.application.use_cases.transactions import (
    TransactionFilters,
    TransactionUseCases,
)
from bank_poc.domain.banking import Account, Transaction
from bank_poc.domain.budgeting import BudgetStatus, GoalStatus
from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    TransactionCategory,
)
from bank_poc.domain.errors import (
    InvalidBudgetError,
    InvalidCategoryError,
    InvalidGoalError,
    InvalidRuleError,
    InvalidSettingsError,
)
from bank_poc.domain.reports import CategoryGrouping, FlowKind
from bank_poc.domain.settings import AIProvider
from tests.fakes import InMemoryUnitOfWork

TODAY = date(2026, 3, 15)


def today() -> date:
    return TODAY


@pytest.fixture
def uow() -> InMemoryUnitOfWork:
    return InMemoryUnitOfWork()


@pytest.fixture
def account(uow: InMemoryUnitOfWork) -> Account:
    return uow.add_account()


@pytest.fixture
def categories(uow: InMemoryUnitOfWork) -> dict[str, Category]:
    food = uow.add_category("Alimentación")
    income = uow.add_category("Ingresos", kind=CategoryKind.INCOME)
    return {
        "food": food,
        "market": uow.add_category("Supermercado", parent=food),
        "restaurant": uow.add_category("Restaurantes", parent=food),
        "income": income,
        "salary": uow.add_category("Nómina", parent=income, kind=CategoryKind.INCOME),
        "transfer": uow.add_category("Transferencias", kind=CategoryKind.TRANSFER),
    }


def categorize(
    uow: InMemoryUnitOfWork, transaction: Transaction, category: Category
) -> TransactionCategory:
    assignment = TransactionCategory.manual(transaction.id, category.id)
    uow.transaction_categories.add(assignment)
    uow.store.commit()
    return assignment


def suggest(
    uow: InMemoryUnitOfWork, transaction: Transaction, category: Category
) -> TransactionCategory:
    assignment = TransactionCategory.by_ai(transaction.id, category.id, 0.9)
    uow.transaction_categories.add(assignment)
    uow.store.commit()
    return assignment


# Transactions


@pytest.fixture
def ledger(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> dict[str, Transaction]:
    found = {
        "market": uow.add_transaction(
            account, "MERCADONA VALENCIA", "-45.20", booking_date=date(2026, 3, 2)
        ),
        "cafe": uow.add_transaction(
            account,
            "TPV CAFÉ",
            "-3.50",
            booking_date=date(2026, 3, 10),
            counterparty="Cafetería Ñandú",
        ),
        "salary": uow.add_transaction(
            account, "NOMINA ACME", "2000.00", booking_date=date(2026, 2, 28)
        ),
        "move": uow.add_transaction(
            account, "TRASPASO AHORRO", "-500.00", booking_date=date(2026, 3, 1)
        ),
        "loose": uow.add_transaction(
            account, "BIZUM", "-20.00", booking_date=date(2026, 1, 20)
        ),
    }
    categorize(uow, found["market"], categories["market"])
    suggest(uow, found["cafe"], categories["restaurant"])
    categorize(uow, found["salary"], categories["salary"])
    categorize(uow, found["move"], categories["transfer"])
    return found


def add_rule(
    uow: InMemoryUnitOfWork, category: Category, pattern: str, **kwargs: object
) -> CategoryRule:
    kwargs.setdefault("field", RuleField.DESCRIPTION)
    kwargs.setdefault("match_type", RuleMatchType.CONTAINS)
    return uow.add_rule(category, pattern, **kwargs)


def ids(views: list) -> list[int]:  # type: ignore[type-arg]
    return [view.id for view in views]


def test_list_transactions_newest_first_with_categories(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    page = TransactionUseCases(uow).search(TransactionFilters(), limit=2, offset=1)

    assert page.total == 5
    assert ids(page.items) == [ledger["market"].id, ledger["move"].id]
    market = page.items[0]
    assert market.category is not None
    assert (market.category.path, market.category.source) == (
        "Alimentación > Supermercado",
        CategorySource.MANUAL,
    )
    assert market.category.confirmed


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (TransactionFilters(date_from=date(2026, 3, 1)), ["cafe", "market", "move"]),
        (TransactionFilters(date_to=date(2026, 2, 28)), ["salary", "loose"]),
        (TransactionFilters(uncategorized=True), ["loose"]),
        (TransactionFilters(min_amount=Decimal("-20")), ["cafe", "salary", "loose"]),
        (TransactionFilters(max_amount=Decimal("-45.20")), ["market", "move"]),
        # Case and whitespace are ignored; counterparty included
        (TransactionFilters(text="  CAFETERÍA   ñandú "), ["cafe"]),
        # Accents in the filter are optional in the text
        (TransactionFilters(text="nómina"), ["salary"]),
        (TransactionFilters(text="mercadona valencia"), ["market"]),
        (TransactionFilters(text="%"), []),
    ],
)
def test_transaction_filters(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    filters: TransactionFilters,
    expected: list[str],
) -> None:
    page = TransactionUseCases(uow).search(filters)

    assert ids(page.items) == [ledger[name].id for name in expected]
    assert page.total == len(expected)


def test_category_filter_includes_subcategories(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    filters = TransactionFilters(category_id=categories["food"].id)

    page = TransactionUseCases(uow).search(filters)

    assert ids(page.items) == [ledger["cafe"].id, ledger["market"].id]


def test_filter_by_account(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    other = uow.add_account(uid="uid-other", identification_hash="hash-other")
    mine = uow.add_transaction(other, "OTRA CUENTA")

    page = TransactionUseCases(uow).search(TransactionFilters(account_id=other.id))

    assert ids(page.items) == [mine.id]


@pytest.mark.parametrize(
    ("filters", "message"),
    [
        (
            TransactionFilters(date_from=date(2026, 3, 2), date_to=date(2026, 3, 1)),
            "date_to",
        ),
        (
            TransactionFilters(min_amount=Decimal(1), max_amount=Decimal(0)),
            "max_amount",
        ),
        (TransactionFilters(category_id=999), "not found"),
        (TransactionFilters(text="x" * 201), "longer"),
    ],
)
def test_invalid_transaction_filters(
    uow: InMemoryUnitOfWork, filters: TransactionFilters, message: str
) -> None:
    with pytest.raises(InvalidInputError, match=message):
        TransactionUseCases(uow).search(filters)


def test_category_and_uncategorized_filters_are_exclusive(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    filters = TransactionFilters(category_id=categories["food"].id, uncategorized=True)

    with pytest.raises(InvalidInputError, match="not both"):
        TransactionUseCases(uow).search(filters)


def test_export_returns_every_match(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    views = TransactionUseCases(uow).export(TransactionFilters(max_amount=Decimal(0)))

    assert ids(views) == [
        ledger[name].id for name in ["cafe", "market", "move", "loose"]
    ]


# Categories


def test_get_category(uow: InMemoryUnitOfWork, categories: dict[str, Category]) -> None:
    assert CategoryUseCases(uow).get(categories["market"].id).path == (
        "Alimentación > Supermercado"
    )
    with pytest.raises(CategoryNotFoundError):
        CategoryUseCases(uow).get(999)


def test_create_category(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    created = CategoryUseCases(uow).create(
        CategoryChanges(name=" Panadería ", parent_id=categories["food"].id)
    )
    top = CategoryUseCases(uow).create(
        CategoryChanges(name="Mascotas", kind=CategoryKind.EXPENSE)
    )

    assert (created.path, created.kind) == (
        "Alimentación > Panadería",
        CategoryKind.EXPENSE,
    )
    assert top.parent is None
    assert uow.commits == 2


def test_create_category_errors(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    use_cases = CategoryUseCases(uow)

    with pytest.raises(DuplicateError):
        use_cases.create(
            CategoryChanges(name="supermercado", parent_id=categories["food"].id)
        )
    with pytest.raises(InvalidInputError):
        use_cases.create(CategoryChanges(name="X", parent_id=999))
    with pytest.raises(InvalidCategoryError):
        use_cases.create(CategoryChanges(name="Sin tipo"))
    assert uow.commits == 0


def test_update_category_renames_and_moves(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    other = uow.add_category("Ocio")

    updated = CategoryUseCases(uow).update(
        categories["restaurant"].id, CategoryChanges(name="Bares", parent_id=other.id)
    )

    assert updated.path == "Ocio > Bares"


def test_update_category_kind_applies_to_subcategories(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    CategoryUseCases(uow).update(
        categories["food"].id,
        CategoryChanges(name="Alimentación", kind=CategoryKind.TRANSFER),
    )

    assert categories["market"].kind == CategoryKind.TRANSFER


def test_update_category_takes_the_parent_kind(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    updated = CategoryUseCases(uow).update(
        categories["market"].id,
        CategoryChanges(name="Supermercado", parent_id=categories["income"].id),
    )

    assert updated.kind == CategoryKind.INCOME


def test_update_category_errors(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    use_cases = CategoryUseCases(uow)
    food = categories["food"].id

    with pytest.raises(CategoryNotFoundError):
        use_cases.update(999, CategoryChanges(name="X"))
    with pytest.raises(DuplicateError):
        use_cases.update(
            categories["market"].id,
            CategoryChanges(name="RESTAURANTES", parent_id=food),
        )
    with pytest.raises(InvalidCategoryError, match="under itself"):
        use_cases.update(
            food,
            CategoryChanges(name="Alimentación", parent_id=categories["market"].id),
        )
    BudgetUseCases(uow, today=today).create(
        BudgetInput(categories["market"].id, date(2026, 1, 1), Decimal(100))
    )
    with pytest.raises(CategoryInUseError, match="budgets"):
        use_cases.update(
            food, CategoryChanges(name="Alimentación", kind=CategoryKind.INCOME)
        )


def test_delete_unused_category_deletes_its_rules_and_budgets(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    market = categories["market"]
    add_rule(uow, market, "MERCADONA")
    BudgetUseCases(uow, today=today).create(
        BudgetInput(market.id, date(2026, 1, 1), Decimal(100))
    )

    result = CategoryUseCases(uow).delete(market.id)

    assert (result.moved_transactions, result.moved_rules) == (0, 0)
    assert uow.categories.get(market.id) is None
    assert uow.category_rules.list_all() == []
    assert uow.budgets.list_all() == []


def test_delete_category_moves_transactions_and_rules(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    restaurant, market = categories["restaurant"], categories["market"]
    rule = add_rule(uow, restaurant, "TPV")

    result = CategoryUseCases(uow).delete(restaurant.id, reassign_to=market.id)

    assert (result.moved_transactions, result.moved_rules) == (1, 1)
    moved = uow.transaction_categories.get(ledger["cafe"].id)
    assert moved is not None
    assert (moved.category_id, moved.source) == (market.id, CategorySource.AI)
    assert rule.category_id == market.id


def test_delete_category_errors(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    use_cases = CategoryUseCases(uow)
    market = categories["market"].id

    with pytest.raises(CategoryNotFoundError):
        use_cases.delete(999)
    with pytest.raises(CategoryInUseError, match="subcategories"):
        use_cases.delete(categories["food"].id)
    with pytest.raises(CategoryInUseError, match="1 transactions"):
        use_cases.delete(market)
    with pytest.raises(InvalidInputError):
        use_cases.delete(market, reassign_to=market)
    with pytest.raises(InvalidInputError):
        use_cases.delete(market, reassign_to=999)
    assert uow.commits == 0


# Rules


def rule_input(category: Category, pattern: str, **kwargs: object) -> RuleInput:
    return RuleInput(category_id=category.id, pattern=pattern, **kwargs)  # type: ignore[arg-type]


def test_create_rule_applies_it(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    saved = RuleUseCases(uow).create(rule_input(categories["food"], "bizum"))

    assert saved.applied_count == 1
    assert saved.category is categories["food"]
    assignment = uow.transaction_categories.get(ledger["loose"].id)
    assert assignment is not None
    assert (assignment.source, assignment.rule) == (CategorySource.RULE, saved.rule)


def test_inactive_rule_is_not_applied(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    saved = RuleUseCases(uow).create(
        rule_input(categories["food"], "bizum", is_active=False)
    )

    assert saved.applied_count == 0
    assert not saved.rule.is_active
    assert uow.transaction_categories.get(ledger["loose"].id) is None


def test_create_rule_errors(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    with pytest.raises(InvalidInputError):
        RuleUseCases(uow).create(RuleInput(category_id=999, pattern="x"))
    with pytest.raises(InvalidRuleError):
        RuleUseCases(uow).create(
            rule_input(categories["food"], "(", match_type=RuleMatchType.REGEX)
        )


def test_list_and_get_rules(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    late = add_rule(uow, categories["market"], "LIDL", priority=200)
    early = add_rule(uow, categories["restaurant"], "BAR", priority=10)

    every = RuleUseCases(uow).list_all()
    market = RuleUseCases(uow).list_all(category_id=categories["market"].id)

    assert [view.rule for view in every] == [early, late]
    assert [view.rule for view in market] == [late]
    assert RuleUseCases(uow).get(early.id).category is categories["restaurant"]
    with pytest.raises(RuleNotFoundError):
        RuleUseCases(uow).get(999)


def test_update_rule_moves_its_unconfirmed_transactions(
    uow: InMemoryUnitOfWork,
    account: Account,
    categories: dict[str, Category],
) -> None:
    first = uow.add_transaction(account, "BAR PACO")
    second = uow.add_transaction(account, "BAR PACO")
    saved = RuleUseCases(uow).create(rule_input(categories["market"], "BAR"))
    confirmed = uow.transaction_categories.get(second.id)
    assert confirmed is not None
    confirmed.confirm()
    uow.store.commit()

    updated = RuleUseCases(uow).update(
        saved.rule.id, rule_input(categories["restaurant"], "BAR", priority=5)
    )

    assert updated.applied_count == 1
    assert updated.rule.priority == 5
    moved = uow.transaction_categories.get(first.id)
    kept = uow.transaction_categories.get(second.id)
    assert moved is not None and kept is not None
    assert moved.category_id == categories["restaurant"].id
    assert kept.category_id == categories["market"].id


def test_update_rule_errors(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    rule = add_rule(uow, categories["market"], "LIDL")

    with pytest.raises(RuleNotFoundError):
        RuleUseCases(uow).update(999, rule_input(categories["market"], "x"))
    with pytest.raises(InvalidInputError):
        RuleUseCases(uow).update(rule.id, RuleInput(category_id=999, pattern="x"))
    with pytest.raises(InvalidRuleError):
        RuleUseCases(uow).update(rule.id, rule_input(categories["market"], "  "))


def test_delete_rule_keeps_the_categories(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    saved = RuleUseCases(uow).create(rule_input(categories["food"], "bizum"))

    RuleUseCases(uow).delete(saved.rule.id)

    assignment = uow.transaction_categories.get(ledger["loose"].id)
    assert assignment is not None
    assert (assignment.category_id, assignment.rule) == (categories["food"].id, None)
    assert uow.category_rules.list_all() == []
    with pytest.raises(RuleNotFoundError):
        RuleUseCases(uow).delete(saved.rule.id)


def test_preview_rule(uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]) -> None:
    preview = RuleUseCases(uow).preview(pattern="a", sample_size=2)

    # Every description but the bizum's
    assert preview.total == 4
    # Uncategorized or unconfirmed AI: the café
    assert preview.applicable == 1
    assert ids(preview.sample) == [ledger["cafe"].id, ledger["market"].id]
    assert uow.category_rules.list_all() == []


def test_preview_rule_by_counterparty(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    preview = RuleUseCases(uow).preview(
        pattern="cafeteria", field=RuleField.COUNTERPARTY
    )

    assert (preview.total, ids(preview.sample)) == (1, [ledger["cafe"].id])


def test_preview_rejects_invalid_rules(uow: InMemoryUnitOfWork) -> None:
    with pytest.raises(InvalidRuleError):
        RuleUseCases(uow).preview(pattern="[", match_type=RuleMatchType.REGEX)


# Dashboard


def test_month_range_defaults_and_limits() -> None:
    assert MonthRange.of(None, None, today=TODAY, default_months=3) == MonthRange(
        date(2026, 1, 1), date(2026, 3, 1)
    )
    assert MonthRange.of(
        date(2025, 5, 9), date(2025, 6, 30), today=TODAY, default_months=1
    ) == MonthRange(date(2025, 5, 1), date(2025, 6, 1))
    with pytest.raises(InvalidInputError, match="before"):
        MonthRange.of(date(2026, 4, 1), None, today=TODAY, default_months=1)
    with pytest.raises(InvalidInputError, match="120"):
        MonthRange.of(date(2016, 3, 1), None, today=TODAY, default_months=1)
    with pytest.raises(InvalidInputError, match="out of range"):
        MonthRange.of(None, date(1, 1, 1), today=TODAY, default_months=2)


def test_monthly_summary(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    summary = DashboardUseCases(uow, today=today).monthly_summary(
        first=date(2026, 1, 1)
    )

    assert [(m.month.month, m.income, m.expenses) for m in summary] == [
        (1, Decimal("0.00"), Decimal("20.00")),
        (2, Decimal("2000.00"), Decimal("0.00")),
        # Including the transfer
        (3, Decimal("0.00"), Decimal("548.70")),
    ]


def test_monthly_summary_defaults_to_twelve_months(uow: InMemoryUnitOfWork) -> None:
    summary = DashboardUseCases(uow, today=today).monthly_summary()

    assert (summary[0].month, summary[-1].month) == (
        date(2025, 4, 1),
        date(2026, 3, 1),
    )


def test_monthly_summary_by_account(
    uow: InMemoryUnitOfWork, ledger: dict[str, Transaction]
) -> None:
    other = uow.add_account(uid="uid-other", identification_hash="hash-other")

    summary = DashboardUseCases(uow, today=today).monthly_summary(account_id=other.id)

    assert all(m.expenses == 0 and m.income == 0 for m in summary)


def test_monthly_balances(uow: InMemoryUnitOfWork, account: Account) -> None:
    other = uow.add_account(uid="uid-other", identification_hash="hash-other")
    uow.add_transaction(account, "NOMINA", "1000.00", booking_date=date(2026, 1, 30))
    uow.add_transaction(
        account,
        "MERCADONA",
        "-100.00",
        booking_date=date(2026, 2, 3),
        balance_after="1400.00",
    )
    uow.add_transaction(
        other, "BIZUM", "-5.00", booking_date=date(2026, 3, 1), balance_after="20.00"
    )
    # Not counted yet
    uow.add_transaction(account, "AMAZON", "-1.00", booking_date=date(2026, 4, 1))

    months = DashboardUseCases(uow, today=today).monthly_balances(
        first=date(2026, 1, 1)
    )

    assert [
        (m.month.month, m.total, [a.balance for a in m.accounts]) for m in months
    ] == [
        (1, Decimal("1500.00"), [Decimal("1500.00"), None]),
        (2, Decimal("1400.00"), [Decimal("1400.00"), None]),
        (3, Decimal("1420.00"), [Decimal("1400.00"), Decimal("20.00")]),
    ]


def test_historical_balances_use_latest_reported_balance(
    uow: InMemoryUnitOfWork, account: Account
) -> None:
    later_account = uow.add_account(uid="uid-later", identification_hash="hash-later")
    uow.add_transaction(
        account, "OLD", "100.00", booking_date=date(2026, 1, 15), balance_after="0.00"
    )
    uow.add_transaction(
        account, "NEW", "-20.00", booking_date=date(2026, 3, 10), balance_after="950.00"
    )
    uow.add_transaction(account, "AFTER", "5.00", booking_date=date(2026, 3, 11))
    uow.add_transaction(
        later_account,
        "LATER ACCOUNT",
        "50.00",
        booking_date=date(2026, 3, 12),
        balance_after="50.00",
    )
    dashboard = DashboardUseCases(uow, today=today)

    january = dashboard.monthly_balances(first=date(2026, 1, 1), last=date(2026, 1, 1))
    through_march = dashboard.monthly_balances(
        first=date(2026, 1, 1), last=date(2026, 3, 1)
    )

    assert january[0].total == through_march[0].total == Decimal("970.00")
    assert [(a.account_id, a.balance) for a in january[0].accounts] == [
        (account.id, Decimal("970.00"))
    ]
    assert through_march[-1].total == Decimal("1005.00")


def test_ignored_accounts_are_left_out_of_the_reports(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    account: Account,
    categories: dict[str, Category],
) -> None:
    BudgetUseCases(uow, today=today).create(budget_input(categories["food"]))
    AccountUseCases(uow, consent_warning_days=14).update_account(
        account.id, AccountInput(ignored=True)
    )
    march = date(2026, 3, 1)

    summary = DashboardUseCases(uow, today=today).monthly_summary(first=march)
    by_account = DashboardUseCases(uow, today=today).monthly_summary(
        first=march, account_id=account.id
    )
    balances = DashboardUseCases(uow, today=today).monthly_balances(first=march)
    budgets = BudgetUseCases(uow, today=today).status()

    assert summary[0].expenses == Decimal("0.00")
    assert by_account[0].expenses == Decimal("548.70")
    assert balances[0].accounts == []
    assert budgets.items[0].progress.spent == Decimal("0.00")


def test_category_totals_default_to_the_current_month(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    dashboard = DashboardUseCases(uow, today=today)

    by_category = dashboard.category_totals()
    by_top = dashboard.category_totals(grouping=CategoryGrouping.TOP)
    income = dashboard.category_totals(
        first=date(2026, 2, 1), last=date(2026, 2, 1), kind=FlowKind.INCOME
    )

    assert [(t.category, t.total) for t in by_category] == [
        (categories["transfer"], Decimal("500.00")),
        (categories["market"], Decimal("45.20")),
        (categories["restaurant"], Decimal("3.50")),
    ]
    assert [(t.category, t.count) for t in by_top] == [
        (categories["transfer"], 1),
        (categories["food"], 2),
    ]
    assert [(t.category, t.total) for t in income] == [
        (categories["salary"], Decimal("2000.00"))
    ]


def test_category_trends(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    trends = DashboardUseCases(uow, today=today).category_trends(first=date(2026, 1, 1))

    assert [(t.category, t.total) for t in trends] == [
        (categories["transfer"], Decimal("500.00")),
        (categories["food"], Decimal("48.70")),
        (None, Decimal("20.00")),
    ]
    assert [m.amount for m in trends[1].months] == [
        Decimal("0.00"),
        Decimal("0.00"),
        Decimal("48.70"),
    ]


def test_trends_default_to_six_months(uow: InMemoryUnitOfWork) -> None:
    assert DashboardUseCases(uow, today=today).category_trends() == []
    dashboard = DashboardUseCases(uow, today=today)
    with pytest.raises(InvalidInputError):
        dashboard.category_trends(first=date(2026, 3, 1), last=date(2026, 2, 1))


# Budgets


def budget_input(
    category: Category, start: date = date(2026, 1, 1), limit: str = "50.00"
) -> BudgetInput:
    return BudgetInput(category.id, start, Decimal(limit))


def test_create_and_list_budgets(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    budgets = BudgetUseCases(uow, today=today)
    restaurant = budgets.create(budget_input(categories["restaurant"]))
    # Any day of the month
    market = budgets.create(budget_input(categories["market"], date(2026, 2, 17)))

    listed = BudgetUseCases(uow, today=today).list_all()

    assert market.budget.start_month == date(2026, 2, 1)
    # By category path
    assert [view.budget for view in listed] == [restaurant.budget, market.budget]
    assert (
        BudgetUseCases(uow, today=today).get(market.budget.id).category
        is categories["market"]
    )


def test_budget_errors(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    budgets = BudgetUseCases(uow, today=today)
    budgets.create(budget_input(categories["market"]))

    with pytest.raises(DuplicateError):
        budgets.create(budget_input(categories["market"], date(2026, 1, 31), "70"))
    with pytest.raises(InvalidInputError, match="expense"):
        budgets.create(budget_input(categories["salary"]))
    with pytest.raises(InvalidInputError, match="not found"):
        budgets.create(BudgetInput(999, date(2026, 1, 1), Decimal(1)))
    with pytest.raises(InvalidBudgetError):
        budgets.create(budget_input(categories["food"], limit="0"))
    with pytest.raises(BudgetNotFoundError):
        BudgetUseCases(uow, today=today).get(999)
    assert len(uow.budgets.list_all()) == 1


def test_update_and_delete_budget(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    january = (
        BudgetUseCases(uow, today=today)
        .create(budget_input(categories["market"]))
        .budget
    )
    BudgetUseCases(uow, today=today).create(
        budget_input(categories["market"], date(2026, 2, 1))
    )
    budgets = BudgetUseCases(uow, today=today)

    with pytest.raises(DuplicateError):
        budgets.update(january.id, budget_input(categories["market"], date(2026, 2, 1)))
    updated = budgets.update(
        january.id, budget_input(categories["food"], date(2026, 3, 9), "80")
    )
    BudgetUseCases(uow, today=today).delete(january.id)

    assert (updated.category, updated.budget.start_month) == (
        categories["food"],
        date(2026, 3, 1),
    )
    assert len(uow.budgets.list_all()) == 1
    with pytest.raises(BudgetNotFoundError):
        BudgetUseCases(uow, today=today).delete(january.id)
    with pytest.raises(BudgetNotFoundError):
        budgets.update(january.id, budget_input(categories["food"]))


def test_budget_status(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    budgets = BudgetUseCases(uow, today=today)
    # Replaced in February
    budgets.create(budget_input(categories["food"], limit="10"))
    budgets.create(budget_input(categories["food"], date(2026, 2, 1), "60"))
    budgets.create(budget_input(categories["market"], limit="45"))
    budgets.create(budget_input(categories["restaurant"], date(2026, 4, 1)))

    status = BudgetUseCases(uow, today=today).status()

    assert status.month == date(2026, 3, 1)
    assert [
        (item.category, item.progress.spent, item.progress.status)
        for item in status.items
    ] == [
        # Its subcategories count
        (categories["food"], Decimal("48.70"), BudgetStatus.WARNING),
        (categories["market"], Decimal("45.20"), BudgetStatus.EXCEEDED),
    ]
    assert status.items[0].budget.limit_amount == Decimal("60")


def test_budget_status_of_a_month_and_account(
    uow: InMemoryUnitOfWork,
    ledger: dict[str, Transaction],
    categories: dict[str, Category],
) -> None:
    BudgetUseCases(uow, today=today).create(budget_input(categories["food"]))
    other = uow.add_account(uid="uid-other", identification_hash="hash-other")

    january = BudgetUseCases(uow, today=today).status(month=date(2026, 1, 20))
    other_account = BudgetUseCases(uow, today=today).status(account_id=other.id)

    assert january.month == date(2026, 1, 1)
    assert january.items[0].progress.spent == Decimal("0.00")
    assert other_account.items[0].progress.status == BudgetStatus.OK
    assert BudgetUseCases(uow, today=today).status(month=date(2025, 12, 1)).items == []


# Goals


def test_goal_lifecycle(uow: InMemoryUnitOfWork) -> None:
    created = GoalUseCases(uow, today=today).create(
        GoalInput("Viaje", Decimal("1000"), date(2026, 6, 30))
    )
    goal_id = created.goal.id

    contributed = GoalUseCases(uow, today=today).contribute(goal_id, Decimal("200"))
    saved = contributed.goal.current_amount
    updated = GoalUseCases(uow, today=today).update(
        goal_id, GoalInput("Viaje a Japón", Decimal("1200"), None, Decimal("1200"))
    )

    assert created.progress.months_left == 4
    assert created.progress.monthly_contribution == Decimal("250.00")
    assert saved == Decimal("200")
    assert contributed.progress.monthly_contribution == Decimal("200.00")
    assert updated.progress.status == GoalStatus.ACHIEVED
    assert [v.goal.name for v in GoalUseCases(uow, today=today).list_all()] == [
        "Viaje a Japón"
    ]
    assert GoalUseCases(uow, today=today).get(goal_id).goal is updated.goal

    GoalUseCases(uow, today=today).delete(goal_id)

    assert GoalUseCases(uow, today=today).list_all() == []


def test_goal_errors(uow: InMemoryUnitOfWork) -> None:
    goal = GoalUseCases(uow, today=today).create(GoalInput("Coche", Decimal("10")))

    for missing in (
        lambda: GoalUseCases(uow, today=today).get(999),
        lambda: GoalUseCases(uow, today=today).update(999, GoalInput("X", Decimal(1))),
        lambda: GoalUseCases(uow, today=today).contribute(999, Decimal(1)),
        lambda: GoalUseCases(uow, today=today).delete(999),
    ):
        with pytest.raises(GoalNotFoundError):
            missing()
    with pytest.raises(InvalidGoalError):
        GoalUseCases(uow, today=today).create(GoalInput("X", Decimal(0)))
    with pytest.raises(InvalidGoalError):
        GoalUseCases(uow, today=today).contribute(goal.goal.id, Decimal("-1"))
    assert goal.goal.current_amount == Decimal("0")


# AI settings


def test_ai_settings_default_to_the_environment(uow: InMemoryUnitOfWork) -> None:
    settings = AISettingsUseCases(uow).get()

    assert settings.llm_provider is None
    assert settings.confidence_threshold is None


def test_update_ai_settings(uow: InMemoryUnitOfWork) -> None:
    ai_settings = AISettingsUseCases(uow)

    ai_settings.update(
        AISettingsInput(
            llm_provider=AIProvider.LLAMACPP, confidence_threshold=Decimal("0.6")
        )
    )
    saved = ai_settings.update(AISettingsInput(llamacpp_model="qwen"))

    assert (saved.llm_provider, saved.llamacpp_model, saved.confidence_threshold) == (
        None,
        "qwen",
        None,
    )
    assert AISettingsUseCases(uow).get().llamacpp_model == "qwen"
    assert uow.commits == 2


def test_invalid_ai_settings_are_not_saved(uow: InMemoryUnitOfWork) -> None:
    with pytest.raises(InvalidSettingsError):
        AISettingsUseCases(uow).update(
            AISettingsInput(confidence_threshold=Decimal("2"))
        )

    assert uow.ai_settings.get() is None
