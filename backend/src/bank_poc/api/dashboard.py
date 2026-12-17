"""Dashboard: income and expenses per month and per category, and balances.

Credits are income and debits are expenses, whatever their category.
"""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from bank_poc.api.deps import (
    GetCategoryTotalsDep,
    GetCategoryTrendsDep,
    GetMonthlyBalancesDep,
    GetMonthlySummaryDep,
)
from bank_poc.api.schemas import CategoryOut, Month, category_out
from bank_poc.domain.reports import CategoryGrouping, FlowKind

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

FromMonth = Annotated[Month | None, Query(description="First month (YYYY-MM)")]
ToMonth = Annotated[
    Month | None,
    Query(description="Last month (YYYY-MM); the current one by default"),
]


class MonthSummaryOut(BaseModel):
    month: Month
    income: Decimal
    expenses: Decimal
    net: Decimal


class AccountBalanceOut(BaseModel):
    account_id: int
    # None before the first transaction of the account
    balance: Decimal | None


class MonthBalanceOut(BaseModel):
    month: Month
    total: Decimal
    accounts: list[AccountBalanceOut]


class CategoryTotalOut(BaseModel):
    # None for uncategorized transactions
    category: CategoryOut | None
    total: Decimal
    count: int


class MonthAmountOut(BaseModel):
    month: Month
    amount: Decimal


class CategoryTrendOut(BaseModel):
    # None for uncategorized transactions
    category: CategoryOut | None
    total: Decimal
    months: list[MonthAmountOut]


@router.get("/monthly")
def monthly_summary(
    summary: GetMonthlySummaryDep,
    from_month: FromMonth = None,
    to_month: ToMonth = None,
    account_id: int | None = None,
) -> list[MonthSummaryOut]:
    """Income, expenses and net per month (the last 12 by default)."""
    return [
        MonthSummaryOut(
            month=item.month,
            income=item.income,
            expenses=item.expenses,
            net=item.net,
        )
        for item in summary.execute(
            first=from_month, last=to_month, account_id=account_id
        )
    ]


@router.get("/balances")
def monthly_balances(
    balances: GetMonthlyBalancesDep,
    from_month: FromMonth = None,
    to_month: ToMonth = None,
) -> list[MonthBalanceOut]:
    """Balance of every account and their total at the end of each month (the
    last 12 by default; the current month up to its latest transaction)."""
    return [
        MonthBalanceOut(
            month=item.month,
            total=item.total,
            accounts=[
                AccountBalanceOut(account_id=a.account_id, balance=a.balance)
                for a in item.accounts
            ],
        )
        for item in balances.execute(first=from_month, last=to_month)
    ]


@router.get("/categories")
def category_totals(
    totals: GetCategoryTotalsDep,
    from_month: Annotated[
        Month | None,
        Query(description="First month (YYYY-MM); the last one by default"),
    ] = None,
    to_month: ToMonth = None,
    account_id: int | None = None,
    kind: FlowKind = FlowKind.EXPENSE,
    grouping: CategoryGrouping = CategoryGrouping.CATEGORY,
) -> list[CategoryTotalOut]:
    """Income or expenses per category, largest first (the current month by
    default)."""
    return [
        CategoryTotalOut(
            category=category_out(item.category) if item.category else None,
            total=item.total,
            count=item.count,
        )
        for item in totals.execute(
            first=from_month,
            last=to_month,
            account_id=account_id,
            kind=kind,
            grouping=grouping,
        )
    ]


@router.get("/trends")
def category_trends(
    trends: GetCategoryTrendsDep,
    from_month: FromMonth = None,
    to_month: ToMonth = None,
    account_id: int | None = None,
    kind: FlowKind = FlowKind.EXPENSE,
    grouping: CategoryGrouping = CategoryGrouping.TOP,
) -> list[CategoryTrendOut]:
    """Monthly income or expenses per category, largest total first (the last
    6 months by default)."""
    return [
        CategoryTrendOut(
            category=category_out(item.category) if item.category else None,
            total=item.total,
            months=[
                MonthAmountOut(month=m.month, amount=m.amount) for m in item.months
            ],
        )
        for item in trends.execute(
            first=from_month,
            last=to_month,
            account_id=account_id,
            kind=kind,
            grouping=grouping,
        )
    ]
