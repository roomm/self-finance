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


class GoalUseCases:
    def __init__(self, uow: UnitOfWork, *, today: Today) -> None:
        self._uow = uow
        self._today = today

    def list_all(self) -> list[GoalView]:
        with self._uow as uow:
            return [self._view(goal) for goal in uow.goals.list_all()]

    def get(self, goal_id: int) -> GoalView:
        with self._uow as uow:
            return self._view(self._goal(uow, goal_id))

    def create(self, data: GoalInput) -> GoalView:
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

    def update(self, goal_id: int, data: GoalInput) -> GoalView:
        with self._uow as uow:
            goal = self._goal(uow, goal_id)
            goal.update(
                name=data.name,
                target_amount=data.target_amount,
                target_date=data.target_date,
                current_amount=data.current_amount,
            )
            uow.commit()
            return self._view(goal)

    def contribute(self, goal_id: int, amount: Decimal) -> GoalView:
        """Add to the saved amount (a negative amount withdraws)."""
        with self._uow as uow:
            goal = self._goal(uow, goal_id)
            goal.contribute(amount)
            uow.commit()
            return self._view(goal)

    def delete(self, goal_id: int) -> None:
        with self._uow as uow:
            uow.goals.delete(self._goal(uow, goal_id))
            uow.commit()

    def _view(self, goal: Goal) -> GoalView:
        return GoalView(goal, goal.progress(self._today()))

    @staticmethod
    def _goal(uow: UnitOfWork, goal_id: int) -> Goal:
        goal = uow.goals.get(goal_id)
        if goal is None:
            raise GoalNotFoundError(f"Goal {goal_id} not found")
        return goal
