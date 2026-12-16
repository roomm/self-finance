"""Categorization: categories, rules and the category assigned to each transaction."""

import dataclasses
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache

from bank_poc.domain.banking import Transaction
from bank_poc.domain.errors import InvalidRuleError

PATTERN_MAX_LENGTH = 500
CONFIDENCE_STEP = Decimal("0.001")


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


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize_text(text: str) -> str:
    """Rules ignore case, accents and repeated whitespace."""
    return " ".join(strip_accents(text).casefold().split())


@lru_cache(maxsize=1024)
def _normalized_pattern(pattern: str) -> str:
    return normalize_text(pattern)


@lru_cache(maxsize=1024)
def _compiled_regex(pattern: str) -> re.Pattern[str] | None:
    try:
        # Not casefolded: that would change escapes such as \D into \d
        return re.compile(strip_accents(pattern), re.IGNORECASE)
    except re.error:
        return None


@dataclass(eq=False)
class Category:
    name: str
    kind: CategoryKind
    parent: Category | None = dataclasses.field(default=None, repr=False)
    id: int = dataclasses.field(init=False)

    @property
    def path(self) -> str:
        """Full name, e.g. "Alimentación > Supermercado"."""
        names: list[str] = []
        node: Category | None = self
        while node is not None:
            names.append(node.name)
            node = node.parent
        return " > ".join(reversed(names))


def leaf_categories(categories: Iterable[Category]) -> list[Category]:
    """Categories without subcategories (the ones transactions are assigned to)."""
    categories = list(categories)
    parents = {c.parent for c in categories if c.parent is not None}
    return [c for c in categories if c not in parents]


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

    @classmethod
    def create(
        cls,
        *,
        category_id: int,
        field: RuleField,
        match_type: RuleMatchType,
        pattern: str,
        priority: int = 100,
    ) -> CategoryRule:
        rule = cls(category_id, field, match_type, pattern.strip(), priority)
        rule.validate()
        return rule

    def validate(self) -> None:
        if not self.pattern.strip():
            raise InvalidRuleError("The rule pattern is empty")
        if len(self.pattern) > PATTERN_MAX_LENGTH:
            raise InvalidRuleError(
                f"The rule pattern is longer than {PATTERN_MAX_LENGTH} characters"
            )
        if self.match_type == RuleMatchType.REGEX:
            try:
                re.compile(strip_accents(self.pattern))
            except re.error as exc:
                raise InvalidRuleError(f"Invalid regular expression: {exc}") from exc

    def matches(self, transaction: Transaction) -> bool:
        return self.matches_text(normalize_text(_field_value(transaction, self.field)))

    def matches_text(self, normalized: str) -> bool:
        """Match against a value already passed through `normalize_text`."""
        if not normalized:
            return False
        match self.match_type:
            case RuleMatchType.CONTAINS:
                return _normalized_pattern(self.pattern) in normalized
            case RuleMatchType.EXACT:
                return _normalized_pattern(self.pattern) == normalized
            case RuleMatchType.REGEX:
                regex = _compiled_regex(self.pattern)
                # Invalid patterns stored by other means never match
                return regex is not None and regex.search(normalized) is not None


def _field_value(transaction: Transaction, field: RuleField) -> str:
    if field == RuleField.DESCRIPTION:
        return transaction.description
    return transaction.counterparty or ""


class RuleSet:
    """Active rules in evaluation order: priority, then the oldest rule first."""

    def __init__(self, rules: Iterable[CategoryRule]) -> None:
        self._rules = sorted(
            (rule for rule in rules if rule.is_active),
            key=lambda rule: (rule.priority, rule.id),
        )

    def __len__(self) -> int:
        return len(self._rules)

    def match(self, transaction: Transaction) -> CategoryRule | None:
        texts = {
            field: normalize_text(_field_value(transaction, field))
            for field in RuleField
        }
        return next(
            (rule for rule in self._rules if rule.matches_text(texts[rule.field])),
            None,
        )


def to_confidence(value: float | Decimal) -> Decimal:
    """Clamp to [0, 1] with the precision stored in the database."""
    confidence = Decimal(str(value)).quantize(CONFIDENCE_STEP)
    return min(max(confidence, Decimal(0)), Decimal(1))


@dataclass(eq=False)
class TransactionCategory:
    """The category assigned to a transaction and how it was decided."""

    transaction_id: int
    category_id: int
    source: CategorySource
    rule: CategoryRule | None = dataclasses.field(default=None, repr=False)
    confidence: Decimal | None = None
    confirmed: bool = False

    @classmethod
    def by_rule(cls, transaction_id: int, rule: CategoryRule) -> TransactionCategory:
        return cls(transaction_id, rule.category_id, CategorySource.RULE, rule=rule)

    @classmethod
    def by_ai(
        cls, transaction_id: int, category_id: int, confidence: float | Decimal
    ) -> TransactionCategory:
        return cls(
            transaction_id,
            category_id,
            CategorySource.AI,
            confidence=to_confidence(confidence),
        )

    @classmethod
    def manual(cls, transaction_id: int, category_id: int) -> TransactionCategory:
        return cls(transaction_id, category_id, CategorySource.MANUAL, confirmed=True)

    def needs_review(self, threshold: Decimal) -> bool:
        """An unconfirmed AI suggestion below the confidence threshold."""
        return (
            self.source == CategorySource.AI
            and not self.confirmed
            and (self.confidence is None or self.confidence < threshold)
        )

    @property
    def replaceable_by_rule(self) -> bool:
        """Only unconfirmed AI suggestions give way to a new rule."""
        return self.source == CategorySource.AI and not self.confirmed

    def confirm(self) -> None:
        self.confirmed = True

    def correct(self, category_id: int) -> None:
        """The user chose the category; choosing the suggested one confirms it."""
        if category_id == self.category_id:
            self.confirm()
            return
        self.category_id = category_id
        self.source = CategorySource.MANUAL
        self.rule = None
        self.confidence = None
        self.confirmed = True

    def assign_rule(self, rule: CategoryRule) -> None:
        self.category_id = rule.category_id
        self.source = CategorySource.RULE
        self.rule = rule
        self.confidence = None
        self.confirmed = False
