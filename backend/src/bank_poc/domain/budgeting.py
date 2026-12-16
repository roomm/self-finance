"""Monthly budgets per category and savings goals."""

import dataclasses
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_UP, Decimal
from enum import StrEnum

from bank_poc.domain.calendar import month_start, months_between
from bank_poc.domain.errors import (
    InvalidBudgetError,
    InvalidGoalError,
    InvalidValueError,
)

CENT = Decimal("0.01")
RATIO_STEP = Decimal("0.0001")
# Money columns are NUMERIC(14, 2)
MONEY_LIMIT = Decimal("1e12")
GOAL_NAME_MAX_LENGTH = 200
BUDGET_WARNING_RATIO = Decimal("0.8")


def check_money(
    amount: Decimal, what: str, *, error: type[InvalidValueError] = InvalidValueError
) -> None:
    """At most two decimals and within the range of the money columns."""
    if not amount.is_finite() or abs(amount) >= MONEY_LIMIT:
        raise error(f"The {what} is too large")
    if amount != amount.quantize(CENT):
        raise error(f"The {what} must have at most two decimals")


def _ratio(part: Decimal, whole: Decimal) -> Decimal:
    return (part / whole).quantize(RATIO_STEP)


class BudgetStatus(StrEnum):
    OK = "ok"
    # From 80% of the limit
    WARNING = "warning"
    # The limit is reached or exceeded
    EXCEEDED = "exceeded"


@dataclass(frozen=True)
class BudgetProgress:
    limit: Decimal
    spent: Decimal
    # Negative when the limit is exceeded
    remaining: Decimal
    ratio: Decimal
    status: BudgetStatus

    @classmethod
    def of(cls, limit: Decimal, spent: Decimal) -> BudgetProgress:
        ratio = _ratio(spent, limit)
        if ratio >= 1:
            status = BudgetStatus.EXCEEDED
        elif ratio >= BUDGET_WARNING_RATIO:
            status = BudgetStatus.WARNING
        else:
            status = BudgetStatus.OK
        return cls(limit, spent, limit - spent, ratio, status)


@dataclass(eq=False)
class Budget:
    """Monthly spending limit for an expense category (and its subcategories).

    It applies from `start_month` until a later budget of the same category
    replaces it.
    """

    category_id: int
    # First day of the first month the limit applies to
    start_month: date
    limit_amount: Decimal
    id: int = field(init=False)

    @classmethod
    def create(
        cls, *, category_id: int, start_month: date, limit_amount: Decimal
    ) -> Budget:
        budget = cls(category_id, start_month, limit_amount)
        budget.validate()
        return budget

    def update(
        self, *, category_id: int, start_month: date, limit_amount: Decimal
    ) -> None:
        dataclasses.replace(
            self,
            category_id=category_id,
            start_month=start_month,
            limit_amount=limit_amount,
        ).validate()
        self.category_id = category_id
        self.start_month = start_month
        self.limit_amount = limit_amount

    def validate(self) -> None:
        if self.start_month != month_start(self.start_month):
            raise InvalidBudgetError("A budget must start on the first day of a month")
        if self.limit_amount <= 0:
            raise InvalidBudgetError("The budget limit must be positive")
        check_money(self.limit_amount, "budget limit", error=InvalidBudgetError)

    def progress(self, spent: Decimal) -> BudgetProgress:
        return BudgetProgress.of(self.limit_amount, spent)


def budgets_for_month(budgets: Iterable[Budget], month: date) -> list[Budget]:
    """The budget that applies to `month` for each category."""
    current: dict[int, Budget] = {}
    for budget in budgets:
        if budget.start_month > month:
            continue
        found = current.get(budget.category_id)
        if found is None or budget.start_month > found.start_month:
            current[budget.category_id] = budget
    return list(current.values())


class GoalStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    ACHIEVED = "achieved"
    # The target date has passed without reaching the target
    OVERDUE = "overdue"


@dataclass(frozen=True)
class GoalProgress:
    ratio: Decimal
    remaining: Decimal
    # Months left to contribute, the current one included; None without a date
    months_left: int | None
    monthly_contribution: Decimal | None
    status: GoalStatus


@dataclass(eq=False)
class Goal:
    """A savings goal; the saved amount is kept up to date by the user."""

    name: str
    target_amount: Decimal
    target_date: date | None = None
    current_amount: Decimal = Decimal("0")
    id: int = field(init=False)

    @classmethod
    def create(
        cls,
        *,
        name: str,
        target_amount: Decimal,
        target_date: date | None = None,
        current_amount: Decimal = Decimal("0"),
    ) -> Goal:
        goal = cls(_goal_name(name), target_amount, target_date, current_amount)
        goal.validate()
        return goal

    def update(
        self,
        *,
        name: str,
        target_amount: Decimal,
        target_date: date | None,
        current_amount: Decimal,
    ) -> None:
        name = _goal_name(name)
        dataclasses.replace(
            self,
            name=name,
            target_amount=target_amount,
            target_date=target_date,
            current_amount=current_amount,
        ).validate()
        self.name = name
        self.target_amount = target_amount
        self.target_date = target_date
        self.current_amount = current_amount

    def contribute(self, amount: Decimal) -> None:
        """Add to the saved amount (negative to withdraw)."""
        if amount == 0:
            raise InvalidGoalError("The contribution cannot be zero")
        check_money(amount, "contribution", error=InvalidGoalError)
        total = self.current_amount + amount
        if total < 0:
            raise InvalidGoalError("The withdrawal is larger than the saved amount")
        check_money(total, "saved amount", error=InvalidGoalError)
        self.current_amount = total

    def validate(self) -> None:
        if self.target_amount <= 0:
            raise InvalidGoalError("The target amount must be positive")
        if self.current_amount < 0:
            raise InvalidGoalError("The saved amount cannot be negative")
        check_money(self.target_amount, "target amount", error=InvalidGoalError)
        check_money(self.current_amount, "saved amount", error=InvalidGoalError)

    def progress(self, today: date) -> GoalProgress:
        """Progress and the monthly contribution needed to reach the target.

        The current month counts as one to contribute in, until the target date
        passes.
        """
        remaining = max(self.target_amount - self.current_amount, Decimal(0))
        remaining = remaining.quantize(CENT)
        ratio = _ratio(self.current_amount, self.target_amount)
        if self.target_date is None:
            months_left = None
        elif self.target_date < today:
            months_left = 0
        else:
            months_left = months_between(today, self.target_date) + 1

        if remaining == 0:
            return GoalProgress(
                ratio, remaining, months_left, Decimal("0.00"), GoalStatus.ACHIEVED
            )
        if months_left is None:
            return GoalProgress(ratio, remaining, None, None, GoalStatus.IN_PROGRESS)
        if months_left == 0:
            # Everything that is left is due now
            return GoalProgress(ratio, remaining, 0, remaining, GoalStatus.OVERDUE)
        monthly = (remaining / months_left).quantize(CENT, rounding=ROUND_UP)
        return GoalProgress(
            ratio, remaining, months_left, monthly, GoalStatus.IN_PROGRESS
        )


def _goal_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidGoalError("The goal name is empty")
    if len(name) > GOAL_NAME_MAX_LENGTH:
        raise InvalidGoalError(
            f"The goal name is longer than {GOAL_NAME_MAX_LENGTH} characters"
        )
    return name
