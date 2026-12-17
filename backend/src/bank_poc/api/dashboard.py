"""Dashboard: income and expenses per month and per category, and balances.

Credits are income and debits are expenses, whatever their category.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from bank_poc.api.deps import DashboardDep, EffectiveSettingsDep, TodayDep
from bank_poc.api.schemas import CategoryOut, Month, category_out
from bank_poc.domain.reports import CategoryGrouping, FlowKind
from bank_poc.infrastructure.ai.dashboard import generate_insights
from bank_poc.infrastructure.ai.providers import LLMError, create_llm_provider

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


class SavedInsightsOut(BaseModel):
    month: Month
    summary: str
    recommendations: list[str]
    generated_at: datetime


@router.get("/insights")
def saved_dashboard_insights(
    dashboard: DashboardDep,
    today: TodayDep,
    month: Annotated[
        Month | None, Query(description="Month to analyze (YYYY-MM)")
    ] = None,
) -> SavedInsightsOut | None:
    """Return the saved analysis without contacting the AI provider."""
    saved = dashboard.get_insights(month or today())
    if saved is None:
        return None
    return SavedInsightsOut.model_validate(saved, from_attributes=True)


@router.post("/insights")
def dashboard_insights(
    dashboard: DashboardDep,
    settings: EffectiveSettingsDep,
    today: TodayDep,
    month: Annotated[
        Month | None, Query(description="Month to analyze (YYYY-MM)")
    ] = None,
) -> SavedInsightsOut:
    """Generate and replace the saved analysis for a month."""
    selected = month or today().replace(day=1)
    summary = dashboard.monthly_summary(first=selected, last=selected)[0]
    categories = dashboard.category_totals(
        first=selected, last=selected, grouping=CategoryGrouping.TOP
    )
    balance = dashboard.monthly_balances(first=selected, last=selected)[0]
    data = {
        "month": selected.strftime("%Y-%m"),
        "income": str(summary.income),
        "expenses": str(summary.expenses),
        "net": str(summary.net),
        "total_balance": str(balance.total) if balance.accounts else None,
        "top_expense_categories": [
            {
                "category": item.category.name if item.category else "Sin categoría",
                "total": str(item.total),
            }
            for item in categories[:10]
        ],
    }
    try:
        provider = create_llm_provider(settings)
        if provider is None:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "La IA no está configurada. Revísala en Ajustes.",
            )
        try:
            result = generate_insights(provider, data)
        finally:
            provider.close()
    except LLMError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "No se pudo generar el resumen con el proveedor de IA.",
        ) from exc
    saved = dashboard.save_insights(selected, result.summary, result.recommendations)
    return SavedInsightsOut.model_validate(saved, from_attributes=True)


@router.get("/monthly")
def monthly_summary(
    dashboard: DashboardDep,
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
        for item in dashboard.monthly_summary(
            first=from_month, last=to_month, account_id=account_id
        )
    ]


@router.get("/balances")
def monthly_balances(
    dashboard: DashboardDep,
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
        for item in dashboard.monthly_balances(first=from_month, last=to_month)
    ]


@router.get("/categories")
def category_totals(
    dashboard: DashboardDep,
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
        for item in dashboard.category_totals(
            first=from_month,
            last=to_month,
            account_id=account_id,
            kind=kind,
            grouping=grouping,
        )
    ]


@router.get("/trends")
def category_trends(
    dashboard: DashboardDep,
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
        for item in dashboard.category_trends(
            first=from_month,
            last=to_month,
            account_id=account_id,
            kind=kind,
            grouping=grouping,
        )
    ]
