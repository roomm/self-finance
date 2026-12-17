"""Months, reports, budgets, goals, AI settings and category changes."""

from datetime import date
from decimal import Decimal

import pytest

from bank_poc.domain.balances import (
    AccountBalance,
    BalanceEntry,
    DayBalance,
    MonthBalance,
    closing_balances,
    monthly_balances,
)
from bank_poc.domain.budgeting import (
    Budget,
    BudgetProgress,
    BudgetStatus,
    Goal,
    GoalStatus,
    budgets_for_month,
    check_money,
)
from bank_poc.domain.calendar import (
    add_months,
    iter_months,
    month_end,
    month_start,
    months_between,
)
from bank_poc.domain.categories import Category, CategoryKind, CategoryTree
from bank_poc.domain.errors import (
    InvalidBudgetError,
    InvalidCategoryError,
    InvalidGoalError,
    InvalidSettingsError,
    InvalidValueError,
)
from bank_poc.domain.reports import (
    CategoryGrouping,
    FlowKind,
    LedgerEntry,
    MonthAmount,
    MonthSummary,
    category_totals,
    category_trends,
    monthly_summary,
    spent_in,
)
from bank_poc.domain.settings import AIProvider, AISettings

JAN = date(2026, 1, 1)
FEB = date(2026, 2, 1)
MAR = date(2026, 3, 1)


def category(
    category_id: int,
    name: str,
    kind: CategoryKind = CategoryKind.EXPENSE,
    parent: Category | None = None,
) -> Category:
    found = Category(name=name, kind=kind, parent=parent)
    found.id = category_id
    return found


@pytest.fixture
def tree() -> CategoryTree:
    food = category(1, "Alimentación")
    income = category(4, "Ingresos", CategoryKind.INCOME)
    return CategoryTree(
        [
            food,
            category(2, "Supermercado", parent=food),
            category(3, "Restaurantes", parent=food),
            income,
            category(5, "Nómina", CategoryKind.INCOME, income),
            category(6, "Transferencias", CategoryKind.TRANSFER),
        ]
    )


def entry(day: date, amount: str, category_id: int | None) -> LedgerEntry:
    return LedgerEntry(day, Decimal(amount), category_id)


# Months


def test_month_arithmetic() -> None:
    assert month_start(date(2026, 2, 17)) == FEB
    assert add_months(date(2026, 11, 1), 3) == date(2027, 2, 1)
    assert add_months(JAN, -1) == date(2025, 12, 1)
    assert month_end(FEB) == date(2026, 2, 28)
    assert month_end(date(2028, 2, 1)) == date(2028, 2, 29)
    assert months_between(date(2025, 11, 30), date(2026, 2, 1)) == 3
    assert list(iter_months(date(2025, 12, 15), FEB)) == [date(2025, 12, 1), JAN, FEB]
    assert list(iter_months(FEB, JAN)) == []


# Reports


def test_monthly_summary_counts_by_sign() -> None:
    entries = [
        entry(date(2026, 1, 5), "2000.00", 5),
        entry(date(2026, 1, 6), "-50.00", 2),
        # Whatever the category: a refund is income, a transfer an expense
        entry(date(2026, 1, 7), "10.00", 2),
        entry(date(2026, 1, 8), "-500.00", 6),
        entry(date(2026, 3, 1), "-5.00", None),
        entry(date(2026, 3, 2), "7.00", None),
    ]

    summary = monthly_summary(entries, JAN, MAR)

    assert summary == [
        MonthSummary(JAN, Decimal("2010.00"), Decimal("550.00")),
        MonthSummary(FEB, Decimal("0.00"), Decimal("0.00")),
        MonthSummary(MAR, Decimal("7.00"), Decimal("5.00")),
    ]
    assert summary[0].net == Decimal("1460.00")


def test_category_totals(tree: CategoryTree) -> None:
    entries = [
        entry(JAN, "-30.00", 2),
        entry(JAN, "-20.00", 3),
        entry(JAN, "-20.00", None),
        entry(JAN, "-15.00", 2),
        entry(JAN, "1000.00", 5),
        # A refund counts as income in its category
        entry(JAN, "5.00", 2),
    ]

    by_category = category_totals(entries, tree)
    by_top = category_totals(entries, tree, grouping=CategoryGrouping.TOP)
    income = category_totals(entries, tree, kind=FlowKind.INCOME)

    assert [(t.category and t.category.id, t.total, t.count) for t in by_category] == [
        (2, Decimal("45.00"), 2),
        # Uncategorized before categories with the same total
        (None, Decimal("20.00"), 1),
        (3, Decimal("20.00"), 1),
    ]
    assert [(t.category and t.category.id, t.total) for t in by_top] == [
        (1, Decimal("65.00")),
        (None, Decimal("20.00")),
    ]
    assert [(t.category and t.category.id, t.total) for t in income] == [
        (5, Decimal("1000.00")),
        (2, Decimal("5.00")),
    ]


def test_category_trends(tree: CategoryTree) -> None:
    entries = [
        entry(date(2026, 1, 3), "-10.00", 2),
        entry(date(2026, 3, 3), "-5.00", 3),
        entry(date(2026, 3, 9), "-50.00", None),
    ]

    trends = category_trends(entries, tree, JAN, MAR)

    assert [(t.category and t.category.id, t.total) for t in trends] == [
        (None, Decimal("50.00")),
        (1, Decimal("15.00")),
    ]
    assert trends[1].months == [
        MonthAmount(JAN, Decimal("10.00")),
        MonthAmount(FEB, Decimal("0.00")),
        MonthAmount(MAR, Decimal("5.00")),
    ]


def test_spent_in() -> None:
    entries = [
        entry(JAN, "-30.00", 2),
        entry(JAN, "5.00", 2),
        entry(JAN, "-99.00", 3),
        entry(JAN, "-1.00", None),
    ]

    # Refunds do not lower the spending
    assert spent_in(entries, frozenset({2})) == Decimal("30.00")
    assert spent_in([], frozenset({2})) == Decimal("0.00")


# Budgets


@pytest.mark.parametrize(
    ("spent", "status", "remaining", "ratio"),
    [
        ("0", BudgetStatus.OK, "200.00", "0.0000"),
        ("159.98", BudgetStatus.OK, "40.02", "0.7999"),
        ("160.00", BudgetStatus.WARNING, "40.00", "0.8000"),
        ("200.00", BudgetStatus.EXCEEDED, "0.00", "1.0000"),
        ("250.00", BudgetStatus.EXCEEDED, "-50.00", "1.2500"),
        # Refunds larger than the spending
        ("-10.00", BudgetStatus.OK, "210.00", "-0.0500"),
    ],
)
def test_budget_progress(
    spent: str, status: BudgetStatus, remaining: str, ratio: str
) -> None:
    budget = Budget.create(
        category_id=1, start_month=JAN, limit_amount=Decimal("200.00")
    )

    assert budget.progress(Decimal(spent)) == BudgetProgress(
        Decimal("200.00"), Decimal(spent), Decimal(remaining), Decimal(ratio), status
    )


@pytest.mark.parametrize(
    ("start_month", "limit", "message"),
    [
        (date(2026, 1, 2), "10", "first day"),
        (JAN, "0", "positive"),
        (JAN, "-1", "positive"),
        (JAN, "1.001", "two decimals"),
        (JAN, "1e12", "too large"),
    ],
)
def test_invalid_budget(start_month: date, limit: str, message: str) -> None:
    with pytest.raises(InvalidBudgetError, match=message):
        Budget.create(
            category_id=1, start_month=start_month, limit_amount=Decimal(limit)
        )


def test_invalid_budget_update_keeps_the_budget() -> None:
    budget = Budget.create(category_id=1, start_month=JAN, limit_amount=Decimal("5"))

    with pytest.raises(InvalidBudgetError):
        budget.update(category_id=2, start_month=FEB, limit_amount=Decimal("0"))

    assert (budget.category_id, budget.start_month, budget.limit_amount) == (
        1,
        JAN,
        Decimal("5"),
    )
    budget.update(category_id=2, start_month=FEB, limit_amount=Decimal("7"))
    assert (budget.category_id, budget.start_month, budget.limit_amount) == (
        2,
        FEB,
        Decimal("7"),
    )


def test_budgets_for_month_takes_the_latest_started() -> None:
    def budget(category_id: int, start_month: date) -> Budget:
        return Budget.create(
            category_id=category_id, start_month=start_month, limit_amount=Decimal(1)
        )

    old, new, future, other = (
        budget(1, JAN),
        budget(1, FEB),
        budget(1, date(2026, 4, 1)),
        budget(2, JAN),
    )

    assert budgets_for_month([new, old, future, other], MAR) == [new, other]
    assert budgets_for_month([old, new], JAN) == [old]
    assert budgets_for_month([future], MAR) == []


def test_check_money() -> None:
    check_money(Decimal("-999999999999.99"), "amount")
    for bad in ("NaN", "Infinity", "1000000000000", "0.001"):
        with pytest.raises(InvalidValueError):
            check_money(Decimal(bad), "amount")


# Goals


def goal(target_date: date | None = None, current: str = "0") -> Goal:
    return Goal.create(
        name="  Viaje   a Japón ",
        target_amount=Decimal("1000.00"),
        target_date=target_date,
        current_amount=Decimal(current),
    )


def test_goal_progress_with_a_date() -> None:
    progress = goal(date(2026, 4, 30), "100.00").progress(date(2026, 1, 15))

    assert progress.ratio == Decimal("0.1000")
    assert progress.remaining == Decimal("900.00")
    # January to April
    assert progress.months_left == 4
    assert progress.monthly_contribution == Decimal("225.00")
    assert progress.status == GoalStatus.IN_PROGRESS


def test_goal_monthly_contribution_rounds_up() -> None:
    progress = goal(date(2026, 3, 1)).progress(date(2026, 1, 31))

    assert progress.monthly_contribution == Decimal("333.34")


def test_goal_without_a_date() -> None:
    progress = goal(None, "250").progress(JAN)

    assert (progress.months_left, progress.monthly_contribution) == (None, None)
    assert progress.status == GoalStatus.IN_PROGRESS


def test_goal_overdue_and_achieved() -> None:
    overdue = goal(date(2026, 1, 31), "400").progress(date(2026, 2, 1))
    achieved = goal(date(2026, 1, 31), "1200").progress(date(2026, 2, 1))

    assert overdue.status == GoalStatus.OVERDUE
    assert (overdue.months_left, overdue.monthly_contribution) == (0, Decimal("600"))
    assert achieved.status == GoalStatus.ACHIEVED
    assert achieved.remaining == Decimal("0.00")
    assert achieved.ratio == Decimal("1.2000")
    assert achieved.monthly_contribution == Decimal("0.00")


def test_goal_name_is_normalized_and_validated() -> None:
    assert goal().name == "Viaje a Japón"
    with pytest.raises(InvalidGoalError, match="empty"):
        Goal.create(name="  ", target_amount=Decimal(1))
    with pytest.raises(InvalidGoalError, match="longer"):
        Goal.create(name="x" * 201, target_amount=Decimal(1))


@pytest.mark.parametrize(
    ("target", "current", "message"),
    [
        ("0", "0", "target amount must be positive"),
        ("10", "-1", "cannot be negative"),
        ("10.001", "0", "two decimals"),
    ],
)
def test_invalid_goal(target: str, current: str, message: str) -> None:
    with pytest.raises(InvalidGoalError, match=message):
        Goal.create(
            name="Goal", target_amount=Decimal(target), current_amount=Decimal(current)
        )


def test_goal_contributions() -> None:
    saving = goal(current="100")

    saving.contribute(Decimal("50.50"))
    saving.contribute(Decimal("-150.50"))

    assert saving.current_amount == Decimal("0.00")
    with pytest.raises(InvalidGoalError, match="zero"):
        saving.contribute(Decimal(0))
    with pytest.raises(InvalidGoalError, match="larger than the saved"):
        saving.contribute(Decimal("-0.01"))
    assert saving.current_amount == Decimal("0.00")


def test_invalid_goal_update_keeps_the_goal() -> None:
    saving = goal()

    with pytest.raises(InvalidGoalError):
        saving.update(
            name="Otro",
            target_amount=Decimal("-1"),
            target_date=None,
            current_amount=Decimal(0),
        )

    assert (saving.name, saving.target_amount) == ("Viaje a Japón", Decimal("1000.00"))


# AI settings


def test_ai_settings_update_normalizes_values() -> None:
    settings = AISettings()

    settings.update(
        llm_provider=AIProvider.OPENROUTER,
        openrouter_model="  openai/gpt-4o  ",
        llamacpp_model="   ",
        confidence_threshold=Decimal("0.75"),
    )

    assert settings.llm_provider == AIProvider.OPENROUTER
    assert settings.openrouter_model == "openai/gpt-4o"
    assert settings.llamacpp_model is None
    assert settings.confidence_threshold == Decimal("0.750")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"confidence_threshold": Decimal("1.01")}, "between 0 and 1"),
        ({"confidence_threshold": Decimal("-0.1")}, "between 0 and 1"),
        ({"openrouter_model": "x" * 201}, "longer than"),
    ],
)
def test_invalid_ai_settings_are_not_applied(
    changes: dict[str, object], message: str
) -> None:
    settings = AISettings(llm_provider=AIProvider.LLAMACPP)
    values: dict[str, object] = {
        "llm_provider": None,
        "openrouter_model": None,
        "llamacpp_model": None,
        "confidence_threshold": None,
    }

    with pytest.raises(InvalidSettingsError, match=message):
        settings.update(**{**values, **changes})  # type: ignore[arg-type]

    assert settings.llm_provider == AIProvider.LLAMACPP


# Category changes


def test_change_renames_and_moves(tree: CategoryTree) -> None:
    restaurants = tree.get(3)
    other = category(7, "Ocio")
    assert restaurants is not None

    tree.change(restaurants, name="  Bares ", kind=CategoryKind.EXPENSE, parent=other)

    assert (restaurants.name, restaurants.parent) == ("Bares", other)


def test_change_kind_applies_to_the_subtree(tree: CategoryTree) -> None:
    food = tree.get(1)
    assert food is not None

    tree.change(food, name="Comida", kind=CategoryKind.TRANSFER, parent=None)

    assert {c.kind for c in tree.descendants(food)} == {CategoryKind.TRANSFER}


def test_change_rejects_cycles_and_kind_mismatch(tree: CategoryTree) -> None:
    food, market, salary = tree.get(1), tree.get(2), tree.get(5)
    assert food is not None and market is not None and salary is not None

    with pytest.raises(InvalidCategoryError, match="under itself"):
        tree.change(food, name="Food", kind=CategoryKind.EXPENSE, parent=market)
    with pytest.raises(InvalidCategoryError, match="under itself"):
        tree.change(food, name="Food", kind=CategoryKind.EXPENSE, parent=food)
    with pytest.raises(InvalidCategoryError, match="cannot be under"):
        tree.change(market, name="Market", kind=CategoryKind.EXPENSE, parent=salary)
    with pytest.raises(InvalidCategoryError):
        tree.change(market, name="A > B", kind=CategoryKind.EXPENSE, parent=food)

    assert (food.name, food.parent, market.name) == (
        "Alimentación",
        None,
        "Supermercado",
    )


# Balances


def balance_entry(
    account_id: int, day: date, amount: str, balance_after: str | None = None
) -> BalanceEntry:
    return BalanceEntry(
        account_id,
        day,
        Decimal(amount),
        Decimal(balance_after) if balance_after is not None else None,
    )


def test_balances_are_rebuilt_from_the_newest_reported_one() -> None:
    entries = [
        # Older pages report balances relative to the page
        balance_entry(1, date(2026, 1, 5), "100.00", "0.00"),
        balance_entry(1, date(2026, 1, 5), "-30.00", "-30.00"),
        balance_entry(1, date(2026, 2, 10), "-20.00", "950.00"),
        balance_entry(1, date(2026, 2, 11), "5.00"),
        balance_entry(2, date(2026, 1, 7), "-10.00", "40.00"),
    ]

    assert closing_balances(entries) == {
        1: [
            DayBalance(date(2026, 1, 5), Decimal("970.00")),
            DayBalance(date(2026, 2, 10), Decimal("950.00")),
            DayBalance(date(2026, 2, 11), Decimal("955.00")),
        ],
        2: [DayBalance(date(2026, 1, 7), Decimal("40.00"))],
    }


def test_balances_start_at_zero_without_reported_ones() -> None:
    entries = [
        balance_entry(1, date(2026, 1, 5), "100.00"),
        balance_entry(1, date(2026, 1, 6), "-30.00"),
    ]

    assert closing_balances(entries) == {
        1: [
            DayBalance(date(2026, 1, 5), Decimal("100.00")),
            DayBalance(date(2026, 1, 6), Decimal("70.00")),
        ]
    }
    assert closing_balances([]) == {}


def test_monthly_balances() -> None:
    entries = [
        balance_entry(1, date(2026, 1, 31), "-10.00", "90.00"),
        balance_entry(2, date(2026, 2, 1), "500.00", "500.00"),
        balance_entry(1, date(2026, 3, 2), "-40.00", "50.00"),
    ]

    months = monthly_balances(entries, date(2025, 12, 1), MAR)

    assert months == [
        MonthBalance(
            date(2025, 12, 1), [AccountBalance(1, None), AccountBalance(2, None)]
        ),
        MonthBalance(
            JAN, [AccountBalance(1, Decimal("90.00")), AccountBalance(2, None)]
        ),
        MonthBalance(
            FEB,
            [AccountBalance(1, Decimal("90.00")), AccountBalance(2, Decimal("500.00"))],
        ),
        MonthBalance(
            MAR,
            [AccountBalance(1, Decimal("50.00")), AccountBalance(2, Decimal("500.00"))],
        ),
    ]
    assert [m.total for m in months] == [
        Decimal("0.00"),
        Decimal("90.00"),
        Decimal("590.00"),
        Decimal("550.00"),
    ]
