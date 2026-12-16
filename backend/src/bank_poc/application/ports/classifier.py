"""AI categorization port.

The input types only carry what may be sent to an external AI provider: the
(redacted) description, the amount and the date. Never the IBAN or the holder.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from bank_poc.domain.categories import CategoryKind


class ClassifierError(Exception):
    """The AI provider failed or returned an unusable answer."""


@dataclass(frozen=True)
class ClassificationItem:
    # Identifies the item within one request
    ref: int
    description: str
    amount: Decimal
    currency: str
    date: date | None


@dataclass(frozen=True)
class CategoryOption:
    id: int
    path: str
    kind: CategoryKind


@dataclass(frozen=True)
class ClassificationExample:
    """A transaction categorized by the user, to guide the model."""

    description: str
    amount: Decimal
    category_id: int


@dataclass(frozen=True)
class Suggestion:
    ref: int
    category_id: int
    # Between 0 and 1
    confidence: Decimal


class TransactionClassifier(Protocol):
    def classify(
        self,
        items: Sequence[ClassificationItem],
        *,
        categories: Sequence[CategoryOption],
        examples: Sequence[ClassificationExample] = (),
    ) -> Sequence[Suggestion]:
        """One suggestion per item it can categorize (items may be left out)."""
        ...
