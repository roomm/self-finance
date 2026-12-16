"""Categorization entities (rules and assignments are used from Phase 4 on)."""

import dataclasses
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class CategoryKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"


class RuleField(StrEnum):
    DESCRIPTION = "description"
    COUNTERPARTY = "counterparty"


class RuleMatchType(StrEnum):
    CONTAINS = "contains"
    EXACT = "exact"
    REGEX = "regex"


class CategorySource(StrEnum):
    RULE = "rule"
    AI = "ai"
    MANUAL = "manual"


@dataclass(eq=False)
class Category:
    name: str
    kind: CategoryKind
    # Excluded from repr: parent and children reference each other
    parent: Category | None = dataclasses.field(default=None, repr=False)
    children: list[Category] = dataclasses.field(default_factory=list, repr=False)
    id: int = dataclasses.field(init=False)


@dataclass(eq=False)
class CategoryRule:
    category_id: int
    field: RuleField
    match_type: RuleMatchType
    pattern: str
    # Lower value = evaluated first
    priority: int = 100
    is_active: bool = True
    id: int = dataclasses.field(init=False)


@dataclass(eq=False)
class TransactionCategory:
    """The category assigned to a transaction and how it was decided."""

    transaction_id: int
    category_id: int
    source: CategorySource
    rule_id: int | None = None
    confidence: Decimal | None = None
    confirmed: bool = False
