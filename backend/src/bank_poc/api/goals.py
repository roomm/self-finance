"""Savings goals."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from bank_poc.api.deps import (
    ContributeToGoalDep,
    CreateGoalDep,
    DeleteGoalDep,
    GetGoalDep,
    ListGoalsDep,
    UpdateGoalDep,
)
from bank_poc.application.use_cases.goals import GoalInput, GoalView
from bank_poc.domain.budgeting import GOAL_NAME_MAX_LENGTH, GoalStatus

router = APIRouter(prefix="/api/goals", tags=["goals"])


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=GOAL_NAME_MAX_LENGTH)
    target_amount: Decimal
    target_date: date | None = None
    # Kept up to date by the user
    current_amount: Decimal = Decimal("0")


class ContributionIn(BaseModel):
    # Negative to withdraw
    amount: Decimal


class GoalProgressOut(BaseModel):
    ratio: Decimal
    remaining: Decimal
    # Months left to contribute, the current one included; None without a date
    months_left: int | None
    # Needed every month to reach the target on time
    monthly_contribution: Decimal | None
    status: GoalStatus


class GoalOut(BaseModel):
    id: int
    name: str
    target_amount: Decimal
    target_date: date | None
    current_amount: Decimal
    progress: GoalProgressOut


def _goal_out(view: GoalView) -> GoalOut:
    goal = view.goal
    return GoalOut(
        id=goal.id,
        name=goal.name,
        target_amount=goal.target_amount,
        target_date=goal.target_date,
        current_amount=goal.current_amount,
        progress=GoalProgressOut.model_validate(view.progress, from_attributes=True),
    )


def _input(body: GoalIn) -> GoalInput:
    return GoalInput(
        name=body.name,
        target_amount=body.target_amount,
        target_date=body.target_date,
        current_amount=body.current_amount,
    )


@router.get("")
def list_goals(list_all: ListGoalsDep) -> list[GoalOut]:
    return [_goal_out(view) for view in list_all.execute()]


@router.get("/{goal_id}")
def get_goal(goal_id: int, get: GetGoalDep) -> GoalOut:
    return _goal_out(get.execute(goal_id))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_goal(body: GoalIn, create: CreateGoalDep) -> GoalOut:
    return _goal_out(create.execute(_input(body)))


@router.put("/{goal_id}")
def update_goal(goal_id: int, body: GoalIn, update: UpdateGoalDep) -> GoalOut:
    return _goal_out(update.execute(goal_id, _input(body)))


@router.post("/{goal_id}/contributions")
def contribute_to_goal(
    goal_id: int, body: ContributionIn, contribute: ContributeToGoalDep
) -> GoalOut:
    """Add to the saved amount (negative to withdraw)."""
    return _goal_out(contribute.execute(goal_id, body.amount))


@router.delete("/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(goal_id: int, delete: DeleteGoalDep) -> None:
    delete.execute(goal_id)
