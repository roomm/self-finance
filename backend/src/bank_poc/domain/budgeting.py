"""Budgets and savings goals (used from Phase 6 on)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(eq=False)
class Budget:
    category_id: int
    # First day of the month the budget applies to
    month: date
    limit_amount: Decimal
    id: int = field(init=False)


@dataclass(eq=False)
class Goal:
    name: str
    target_amount: Decimal
    target_date: date | None = None
    current_amount: Decimal = Decimal("0")
    id: int = field(init=False)
