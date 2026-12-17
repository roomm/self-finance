"""Dashboard: monthly income and expenses, by category and over time, and the
balance of the accounts."""

from dataclasses import dataclass
from datetime import UTC, date, datetime

from bank_poc.application.clock import Today
from bank_poc.application.errors import InvalidInputError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.balances import MonthBalance, monthly_balances
from bank_poc.domain.calendar import add_months, month_end, month_start, months_between
from bank_poc.domain.categories import CategoryTree
from bank_poc.domain.insights import SavedInsights
from bank_poc.domain.reports import (
    CategoryGrouping,
    CategoryTotal,
    CategoryTrend,
    FlowKind,
    LedgerEntry,
    MonthSummary,
    category_totals,
    category_trends,
    monthly_summary,
)

MAX_MONTHS = 120
DEFAULT_SUMMARY_MONTHS = 12
DEFAULT_TREND_MONTHS = 6


@dataclass(frozen=True)
class MonthRange:
    first: date
    last: date

    @classmethod
    def of(
        cls,
        first: date | None,
        last: date | None,
        *,
        today: date,
        default_months: int,
    ) -> MonthRange:
        """Months from `first` to `last`; by default, up to the current month."""
        last = month_start(last or today)
        try:
            first = month_start(first or add_months(last, 1 - default_months))
        except ValueError as exc:
            raise InvalidInputError("The months are out of range") from exc
        if last < first:
            raise InvalidInputError("The last month is before the first one")
        if months_between(first, last) + 1 > MAX_MONTHS:
            raise InvalidInputError(f"At most {MAX_MONTHS} months at a time")
        return cls(first, last)


class DashboardUseCases:
    def __init__(self, uow: UnitOfWork, *, today: Today) -> None:
        self._uow = uow
        self._today = today

    def get_insights(self, month: date) -> SavedInsights | None:
        with self._uow as uow:
            return uow.insights.get(month_start(month))

    def save_insights(
        self, month: date, summary: str, recommendations: list[str]
    ) -> SavedInsights:
        insights = SavedInsights(
            month_start(month), summary, recommendations, datetime.now(UTC)
        )
        with self._uow as uow:
            uow.insights.save(insights)
            uow.commit()
        return insights

    def monthly_summary(
        self,
        *,
        first: date | None = None,
        last: date | None = None,
        account_id: int | None = None,
    ) -> list[MonthSummary]:
        """Income, expenses and net per month (12 months up to now by default)."""
        months = self._range(first, last, DEFAULT_SUMMARY_MONTHS)
        with self._uow as uow:
            entries = uow.transactions.ledger(
                months.first, month_end(months.last), account_id=account_id
            )
            return monthly_summary(entries, months.first, months.last)

    def monthly_balances(
        self, *, first: date | None = None, last: date | None = None
    ) -> list[MonthBalance]:
        """Balance of every account at the end of each month (12 months up to
        now by default)."""
        months = self._range(first, last, DEFAULT_SUMMARY_MONTHS)
        with self._uow as uow:
            entries = uow.transactions.balance_history()
            return monthly_balances(entries, months.first, months.last)

    def category_totals(
        self,
        *,
        first: date | None = None,
        last: date | None = None,
        account_id: int | None = None,
        kind: FlowKind = FlowKind.EXPENSE,
        grouping: CategoryGrouping = CategoryGrouping.CATEGORY,
    ) -> list[CategoryTotal]:
        """Income or expenses per category (the current month by default)."""
        months = self._range(first, last, 1)
        with self._uow as uow:
            entries, tree = self._load(uow, months, account_id)
            return category_totals(entries, tree, kind=kind, grouping=grouping)

    def category_trends(
        self,
        *,
        first: date | None = None,
        last: date | None = None,
        account_id: int | None = None,
        kind: FlowKind = FlowKind.EXPENSE,
        grouping: CategoryGrouping = CategoryGrouping.TOP,
    ) -> list[CategoryTrend]:
        """Monthly income or expenses per category (6 months up to now by
        default)."""
        months = self._range(first, last, DEFAULT_TREND_MONTHS)
        with self._uow as uow:
            entries, tree = self._load(uow, months, account_id)
            return category_trends(
                entries, tree, months.first, months.last, kind=kind, grouping=grouping
            )

    def _range(
        self, first: date | None, last: date | None, default_months: int
    ) -> MonthRange:
        return MonthRange.of(
            first, last, today=self._today(), default_months=default_months
        )

    @staticmethod
    def _load(
        uow: UnitOfWork, months: MonthRange, account_id: int | None
    ) -> tuple[list[LedgerEntry], CategoryTree]:
        entries = uow.transactions.ledger(
            months.first, month_end(months.last), account_id=account_id
        )
        return list(entries), CategoryTree(uow.categories.list_all())
