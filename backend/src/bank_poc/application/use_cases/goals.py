"""Savings goals and the monthly contribution needed to reach them."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bank_poc.application.clock import Today
from bank_poc.application.errors import GoalNotFoundError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.budgeting import Goal, GoalProgress


@dataclass(frozen=True)
class GoalInput:
    name: str
    target_amount: Decimal
    target_date: date | None = None
    current_amount: Decimal = Decimal("0")


@dataclass(frozen=True)
class GoalView:
    goal: Goal
    progress: GoalProgress


def _goal(uow: UnitOfWork, goal_id: int) -> Goal:
    goal = uow.goals.get(goal_id)
    if goal is None:
        raise GoalNotFoundError(f"Goal {goal_id} not found")
    return goal


class _GoalUseCase:
    def __init__(self, uow: UnitOfWork, *, today: Today) -> None:
        self._uow = uow
        self._today = today

    def _view(self, goal: Goal) -> GoalView:
        return GoalView(goal, goal.progress(self._today()))


class ListGoals(_GoalUseCase):
    def execute(self) -> list[GoalView]:
        with self._uow as uow:
            return [self._view(goal) for goal in uow.goals.list_all()]


class GetGoal(_GoalUseCase):
    def execute(self, goal_id: int) -> GoalView:
        with self._uow as uow:
            return self._view(_goal(uow, goal_id))


class CreateGoal(_GoalUseCase):
    def execute(self, data: GoalInput) -> GoalView:
        with self._uow as uow:
            goal = Goal.create(
                name=data.name,
                target_amount=data.target_amount,
                target_date=data.target_date,
                current_amount=data.current_amount,
            )
            uow.goals.add(goal)
            uow.commit()
            return self._view(goal)


class UpdateGoal(_GoalUseCase):
    def execute(self, goal_id: int, data: GoalInput) -> GoalView:
        with self._uow as uow:
            goal = _goal(uow, goal_id)
            goal.update(
                name=data.name,
                target_amount=data.target_amount,
                target_date=data.target_date,
                current_amount=data.current_amount,
            )
            uow.commit()
            return self._view(goal)


class ContributeToGoal(_GoalUseCase):
    """Add to the saved amount (a negative amount withdraws)."""

    def execute(self, goal_id: int, amount: Decimal) -> GoalView:
        with self._uow as uow:
            goal = _goal(uow, goal_id)
            goal.contribute(amount)
            uow.commit()
            return self._view(goal)


class DeleteGoal:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, goal_id: int) -> None:
        with self._uow as uow:
            uow.goals.delete(_goal(uow, goal_id))
            uow.commit()
