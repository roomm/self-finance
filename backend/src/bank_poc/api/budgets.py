"""Monthly budgets per expense category."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel

from bank_poc.api.deps import (
    CreateBudgetDep,
    DeleteBudgetDep,
    GetBudgetDep,
    GetBudgetStatusDep,
    ListBudgetsDep,
    UpdateBudgetDep,
)
from bank_poc.api.schemas import Month
from bank_poc.application.use_cases.budgets import BudgetInput, BudgetView
from bank_poc.domain.budgeting import Budget, BudgetStatus
from bank_poc.domain.categories import Category

router = APIRouter(prefix="/api/budgets", tags=["budgets"])


class BudgetIn(BaseModel):
    category_id: int
    # It applies from this month until a later budget of the category
    start_month: Month
    limit_amount: Decimal


class BudgetOut(BaseModel):
    id: int
    category_id: int
    category_path: str
    start_month: Month
    limit_amount: Decimal


class BudgetProgressOut(BaseModel):
    limit: Decimal
    spent: Decimal
    # Negative when the limit is exceeded
    remaining: Decimal
    # Spent over limit
    ratio: Decimal
    # "warning" from 80% of the limit, "exceeded" from 100%
    status: BudgetStatus


class BudgetStatusOut(BaseModel):
    budget: BudgetOut
    progress: BudgetProgressOut


class MonthBudgetsOut(BaseModel):
    month: Month
    items: list[BudgetStatusOut]


def _budget_out(budget: Budget, category: Category) -> BudgetOut:
    return BudgetOut(
        id=budget.id,
        category_id=budget.category_id,
        category_path=category.path,
        start_month=budget.start_month,
        limit_amount=budget.limit_amount,
    )


def _view_out(view: BudgetView) -> BudgetOut:
    return _budget_out(view.budget, view.category)


def _input(body: BudgetIn) -> BudgetInput:
    return BudgetInput(
        category_id=body.category_id,
        start_month=body.start_month,
        limit_amount=body.limit_amount,
    )


@router.get("")
def list_budgets(list_all: ListBudgetsDep) -> list[BudgetOut]:
    """Every budget, by category and start month."""
    return [_view_out(view) for view in list_all.execute()]


@router.get("/status")
def budget_status(
    get_status: GetBudgetStatusDep,
    month: Annotated[
        Month | None, Query(description="YYYY-MM; the current one by default")
    ] = None,
    account_id: int | None = None,
) -> MonthBudgetsOut:
    """The budgets that apply to a month and how much of each is spent (the
    category and its subcategories)."""
    result = get_status.execute(month=month, account_id=account_id)
    return MonthBudgetsOut(
        month=result.month,
        items=[
            BudgetStatusOut(
                budget=_budget_out(item.budget, item.category),
                progress=BudgetProgressOut.model_validate(
                    item.progress, from_attributes=True
                ),
            )
            for item in result.items
        ],
    )


@router.get("/{budget_id}")
def get_budget(budget_id: int, get: GetBudgetDep) -> BudgetOut:
    return _view_out(get.execute(budget_id))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_budget(body: BudgetIn, create: CreateBudgetDep) -> BudgetOut:
    return _view_out(create.execute(_input(body)))


@router.put("/{budget_id}")
def update_budget(budget_id: int, body: BudgetIn, update: UpdateBudgetDep) -> BudgetOut:
    return _view_out(update.execute(budget_id, _input(body)))


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: int, delete: DeleteBudgetDep) -> None:
    delete.execute(budget_id)
