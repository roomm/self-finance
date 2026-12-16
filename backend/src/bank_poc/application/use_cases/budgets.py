"""Monthly budgets per expense category and how much of them is spent."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bank_poc.application.clock import Today
from bank_poc.application.errors import (
    BudgetNotFoundError,
    DuplicateError,
    InvalidInputError,
)
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.budgeting import Budget, BudgetProgress, budgets_for_month
from bank_poc.domain.calendar import month_end, month_start
from bank_poc.domain.categories import Category, CategoryKind, CategoryTree
from bank_poc.domain.reports import spent_in


@dataclass(frozen=True)
class BudgetInput:
    category_id: int
    # Any day of the first month the limit applies to
    start_month: date
    limit_amount: Decimal


@dataclass(frozen=True)
class BudgetView:
    budget: Budget
    category: Category


@dataclass(frozen=True)
class BudgetStatusView:
    budget: Budget
    category: Category
    progress: BudgetProgress


@dataclass(frozen=True)
class MonthBudgets:
    month: date
    items: list[BudgetStatusView]


def _view(tree: CategoryTree, budget: Budget) -> BudgetView:
    category = tree.get(budget.category_id)
    if category is None:  # pragma: no cover - guaranteed by the foreign key
        raise InvalidInputError(f"Category {budget.category_id} not found")
    return BudgetView(budget, category)


def _by_path(views: list[BudgetView]) -> list[BudgetView]:
    return sorted(views, key=lambda v: (v.category.path, v.budget.start_month))


def _expense_category(tree: CategoryTree, category_id: int) -> Category:
    category = tree.get(category_id)
    if category is None:
        raise InvalidInputError(f"Category {category_id} not found")
    if category.kind != CategoryKind.EXPENSE:
        raise InvalidInputError("Budgets are only for expense categories")
    return category


def _check_unique(
    uow: UnitOfWork, category_id: int, start_month: date, *, ignore: Budget | None
) -> None:
    # Before changing any budget: the query may flush pending changes
    for other in uow.budgets.list_all():
        if (
            other is not ignore
            and other.category_id == category_id
            and other.start_month == start_month
        ):
            raise DuplicateError(
                "The category already has a budget from that month: change it"
            )


def _budget(uow: UnitOfWork, budget_id: int) -> Budget:
    budget = uow.budgets.get(budget_id)
    if budget is None:
        raise BudgetNotFoundError(f"Budget {budget_id} not found")
    return budget


class ListBudgets:
    """Every budget, by category and start month."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self) -> list[BudgetView]:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            return _by_path([_view(tree, b) for b in uow.budgets.list_all()])


class GetBudget:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, budget_id: int) -> BudgetView:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            return _view(tree, _budget(uow, budget_id))


class CreateBudget:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, data: BudgetInput) -> BudgetView:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            category = _expense_category(tree, data.category_id)
            budget = Budget.create(
                category_id=category.id,
                start_month=month_start(data.start_month),
                limit_amount=data.limit_amount,
            )
            _check_unique(uow, budget.category_id, budget.start_month, ignore=None)
            uow.budgets.add(budget)
            uow.commit()
            return BudgetView(budget, category)


class UpdateBudget:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, budget_id: int, data: BudgetInput) -> BudgetView:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            budget = _budget(uow, budget_id)
            category = _expense_category(tree, data.category_id)
            start_month = month_start(data.start_month)
            _check_unique(uow, category.id, start_month, ignore=budget)
            budget.update(
                category_id=category.id,
                start_month=start_month,
                limit_amount=data.limit_amount,
            )
            uow.commit()
            return BudgetView(budget, category)


class DeleteBudget:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, budget_id: int) -> None:
        with self._uow as uow:
            uow.budgets.delete(_budget(uow, budget_id))
            uow.commit()


class GetBudgetStatus:
    """The budgets that apply to a month (the current one by default), with
    the spending in each category and its subcategories."""

    def __init__(self, uow: UnitOfWork, *, today: Today) -> None:
        self._uow = uow
        self._today = today

    def execute(
        self, *, month: date | None = None, account_id: int | None = None
    ) -> MonthBudgets:
        month = month_start(month or self._today())
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            budgets = budgets_for_month(uow.budgets.list_all(), month)
            entries = (
                list(
                    uow.transactions.ledger(
                        month, month_end(month), account_id=account_id
                    )
                )
                if budgets
                else []
            )
            items: list[BudgetStatusView] = []
            for view in _by_path([_view(tree, b) for b in budgets]):
                spent = spent_in(entries, tree.descendant_ids(view.category))
                items.append(
                    BudgetStatusView(
                        view.budget, view.category, view.budget.progress(spent)
                    )
                )
            return MonthBudgets(month, items)
