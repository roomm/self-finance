"""Categorization: categories, rules and the category assigned to each transaction."""

import dataclasses
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache

from bank_poc.domain.banking import Transaction
from bank_poc.domain.errors import InvalidCategoryError, InvalidRuleError

PATTERN_MAX_LENGTH = 500
CATEGORY_NAME_MAX_LENGTH = 100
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

    @classmethod
    def create(
        cls,
        name: str,
        *,
        kind: CategoryKind | None = None,
        parent: Category | None = None,
    ) -> Category:
        """Subcategories share the kind of their parent (the default)."""
        if kind is None:
            if parent is None:
                raise InvalidCategoryError("A top-level category needs a kind")
            kind = parent.kind
        category = cls(_category_name(name), kind)
        category.move_to(parent)
        return category

    def rename(self, name: str) -> None:
        self.name = _category_name(name)

    def move_to(self, parent: Category | None) -> None:
        if parent is not None:
            if parent is self or self in parent.ancestors():
                raise InvalidCategoryError(
                    "A category cannot be moved under itself or its subcategories"
                )
            if parent.kind != self.kind:
                raise InvalidCategoryError(
                    f"A {self.kind} category cannot be under a {parent.kind} one"
                )
        self.parent = parent

    def ancestors(self) -> list[Category]:
        """Parent first, then its parent, up to the top-level category."""
        found: list[Category] = []
        node = self.parent
        while node is not None:
            found.append(node)
            node = node.parent
        return found

    @property
    def root(self) -> Category:
        ancestors = self.ancestors()
        return ancestors[-1] if ancestors else self

    @property
    def path(self) -> str:
        """Full name, e.g. "Alimentación > Supermercado"."""
        names: list[str] = []
        node: Category | None = self
        while node is not None:
            names.append(node.name)
            node = node.parent
        return " > ".join(reversed(names))


def _category_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidCategoryError("The category name is empty")
    if len(name) > CATEGORY_NAME_MAX_LENGTH:
        raise InvalidCategoryError(
            f"The category name is longer than {CATEGORY_NAME_MAX_LENGTH} characters"
        )
    if ">" in name:
        # Reserved as the path separator
        raise InvalidCategoryError("The category name cannot contain '>'")
    return name


class CategoryTree:
    """All the categories, to navigate parents and subcategories."""

    def __init__(self, categories: Iterable[Category]) -> None:
        self._by_id = {category.id: category for category in categories}
        self._children: dict[int, list[Category]] = {}
        for category in self._by_id.values():
            if category.parent is not None:
                self._children.setdefault(category.parent.id, []).append(category)

    def __iter__(self) -> Iterator[Category]:
        return iter(self._by_id.values())

    def get(self, category_id: int | None) -> Category | None:
        return self._by_id.get(category_id) if category_id is not None else None

    def children(self, category: Category) -> list[Category]:
        return list(self._children.get(category.id, []))

    def descendants(self, category: Category) -> list[Category]:
        """The category and all its subcategories, at any depth."""
        found = [category]
        for node in found:
            found.extend(self._children.get(node.id, []))
        return found

    def descendant_ids(self, category: Category) -> frozenset[int]:
        return frozenset(node.id for node in self.descendants(category))

    def change(
        self,
        category: Category,
        *,
        name: str,
        kind: CategoryKind,
        parent: Category | None,
    ) -> None:
        """Rename, move and change the kind; subcategories get the new kind too."""
        name = _category_name(name)
        subtree = self.descendants(category)
        if parent is not None:
            if parent in subtree:
                raise InvalidCategoryError(
                    "A category cannot be moved under itself or its subcategories"
                )
            if parent.kind != kind:
                raise InvalidCategoryError(
                    f"A {kind} category cannot be under a {parent.kind} one"
                )
        for node in subtree:
            node.kind = kind
        category.name = name
        category.parent = parent

    def find_sibling(
        self, name: str, parent: Category | None, *, exclude: Category | None = None
    ) -> Category | None:
        """A category named `name` (ignoring case) with the same parent."""
        wanted = name.casefold()
        return next(
            (
                category
                for category in self._by_id.values()
                if category.parent is parent
                and category is not exclude
                and category.name.casefold() == wanted
            ),
            None,
        )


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

    def update(
        self,
        *,
        category_id: int,
        field: RuleField,
        match_type: RuleMatchType,
        pattern: str,
        priority: int,
        is_active: bool,
    ) -> None:
        changed = dataclasses.replace(
            self,
            category_id=category_id,
            field=field,
            match_type=match_type,
            pattern=pattern.strip(),
            priority=priority,
            is_active=is_active,
        )
        changed.validate()
        self.category_id = changed.category_id
        self.field = changed.field
        self.match_type = changed.match_type
        self.pattern = changed.pattern
        self.priority = changed.priority
        self.is_active = changed.is_active

    def move_to_category(self, category_id: int) -> None:
        self.category_id = category_id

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

    def matches_values(self, description: str, counterparty: str | None) -> bool:
        value = description if self.field == RuleField.DESCRIPTION else counterparty
        return self.matches_text(normalize_text(value or ""))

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

    def move_to_category(self, category_id: int) -> None:
        """Keep how it was decided (its category is being merged into another)."""
        self.category_id = category_id

    def forget_rule(self) -> None:
        """The rule that decided it is deleted; the category is kept."""
        self.rule = None

    def assign_rule(self, rule: CategoryRule) -> None:
        self.category_id = rule.category_id
        self.source = CategorySource.RULE
        self.rule = rule
        self.confidence = None
        self.confirmed = False
