"""Income and expense reports over the ledger (dated amounts and their category).

Transactions in a transfer category are not income nor expenses. Otherwise the
category kind decides: a refund in an expense category lowers the expenses
instead of counting as income. Uncategorized transactions count by their sign.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from bank_poc.domain.calendar import iter_months, month_start
from bank_poc.domain.categories import Category, CategoryKind, CategoryTree

ZERO = Decimal("0.00")


class FlowKind(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


class CategoryGrouping(StrEnum):
    # The category assigned to each transaction
    CATEGORY = "category"
    # Its top-level category
    TOP = "top"


@dataclass(frozen=True)
class LedgerEntry:
    day: date
    # Signed: negative for debits
    amount: Decimal
    category_id: int | None


@dataclass(frozen=True)
class Flow:
    kind: FlowKind
    # Positive income or expense; negative for refunds and reversals
    amount: Decimal


def flow_of(entry: LedgerEntry, category: Category | None) -> Flow | None:
    """How an entry counts in the reports; None for transfers."""
    if category is None:
        if entry.amount > 0:
            return Flow(FlowKind.INCOME, entry.amount)
        return Flow(FlowKind.EXPENSE, -entry.amount)
    match category.kind:
        case CategoryKind.TRANSFER:
            return None
        case CategoryKind.INCOME:
            return Flow(FlowKind.INCOME, entry.amount)
        case CategoryKind.EXPENSE:
            return Flow(FlowKind.EXPENSE, -entry.amount)


@dataclass(frozen=True)
class MonthSummary:
    month: date
    income: Decimal
    expenses: Decimal

    @property
    def net(self) -> Decimal:
        return self.income - self.expenses


def monthly_summary(
    entries: Iterable[LedgerEntry], tree: CategoryTree, first: date, last: date
) -> list[MonthSummary]:
    """Income and expenses of every month from `first` to `last`."""
    income: dict[date, Decimal] = defaultdict(lambda: ZERO)
    expenses: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for entry in entries:
        flow = flow_of(entry, tree.get(entry.category_id))
        if flow is None:
            continue
        totals = income if flow.kind == FlowKind.INCOME else expenses
        totals[month_start(entry.day)] += flow.amount
    return [
        MonthSummary(month, income[month], expenses[month])
        for month in iter_months(first, last)
    ]


@dataclass(frozen=True)
class CategoryTotal:
    # None for uncategorized transactions
    category: Category | None
    total: Decimal
    count: int


def _grouped(category: Category | None, grouping: CategoryGrouping) -> Category | None:
    if category is None or grouping == CategoryGrouping.CATEGORY:
        return category
    return category.root


def _flows_by_group(
    entries: Iterable[LedgerEntry],
    tree: CategoryTree,
    kind: FlowKind,
    grouping: CategoryGrouping,
) -> Iterable[tuple[Category | None, LedgerEntry, Decimal]]:
    for entry in entries:
        category = tree.get(entry.category_id)
        flow = flow_of(entry, category)
        if flow is not None and flow.kind == kind:
            yield _grouped(category, grouping), entry, flow.amount


def _by_total(total: Decimal, category: Category | None) -> tuple[Decimal, str]:
    # Largest first; uncategorized ("") before categories with the same total
    return (-total, category.path if category is not None else "")


def category_totals(
    entries: Iterable[LedgerEntry],
    tree: CategoryTree,
    *,
    kind: FlowKind = FlowKind.EXPENSE,
    grouping: CategoryGrouping = CategoryGrouping.CATEGORY,
) -> list[CategoryTotal]:
    """Income or expenses per category, largest first."""
    totals: dict[Category | None, Decimal] = defaultdict(lambda: ZERO)
    counts: dict[Category | None, int] = defaultdict(int)
    for group, _entry, amount in _flows_by_group(entries, tree, kind, grouping):
        totals[group] += amount
        counts[group] += 1
    found = [CategoryTotal(group, totals[group], counts[group]) for group in totals]
    return sorted(found, key=lambda t: _by_total(t.total, t.category))


@dataclass(frozen=True)
class MonthAmount:
    month: date
    amount: Decimal


@dataclass(frozen=True)
class CategoryTrend:
    category: Category | None
    total: Decimal
    months: list[MonthAmount]


def category_trends(
    entries: Iterable[LedgerEntry],
    tree: CategoryTree,
    first: date,
    last: date,
    *,
    kind: FlowKind = FlowKind.EXPENSE,
    grouping: CategoryGrouping = CategoryGrouping.TOP,
) -> list[CategoryTrend]:
    """Monthly income or expenses per category, largest total first."""
    totals: dict[Category | None, dict[date, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: ZERO)
    )
    for group, entry, amount in _flows_by_group(entries, tree, kind, grouping):
        totals[group][month_start(entry.day)] += amount
    months = list(iter_months(first, last))
    trends = [
        CategoryTrend(
            group,
            sum((by_month[m] for m in months), ZERO),
            [MonthAmount(m, by_month[m]) for m in months],
        )
        for group, by_month in totals.items()
    ]
    return sorted(trends, key=lambda t: _by_total(t.total, t.category))


def spent_in(entries: Iterable[LedgerEntry], category_ids: frozenset[int]) -> Decimal:
    """Net spending in the given categories (refunds lower it)."""
    return sum((-e.amount for e in entries if e.category_id in category_ids), ZERO)
