"""Manual review of categories: list AI suggestions, confirm or correct them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bank_poc.application.errors import (
    CategoryNotFoundError,
    NotCategorizedError,
    TransactionNotFoundError,
)
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import Transaction
from bank_poc.domain.categories import (
    Category,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    TransactionCategory,
)


@dataclass(frozen=True)
class CategoryAssignment:
    transaction_id: int
    category_id: int
    category_path: str
    source: CategorySource
    confidence: Decimal | None
    confirmed: bool

    @classmethod
    def of(
        cls, assignment: TransactionCategory, category: Category
    ) -> CategoryAssignment:
        return cls(
            transaction_id=assignment.transaction_id,
            category_id=category.id,
            category_path=category.path,
            source=assignment.source,
            confidence=assignment.confidence,
            confirmed=assignment.confirmed,
        )


@dataclass(frozen=True)
class ReviewItem:
    transaction_id: int
    booking_date: date | None
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None
    category_id: int
    category_path: str
    confidence: Decimal | None


@dataclass(frozen=True)
class ReviewPage:
    total: int
    items: list[ReviewItem]


@dataclass(frozen=True)
class NewRule:
    pattern: str
    field: RuleField = RuleField.DESCRIPTION
    match_type: RuleMatchType = RuleMatchType.CONTAINS
    priority: int = 100


@dataclass(frozen=True)
class CorrectionResult:
    assignment: CategoryAssignment
    rule_id: int | None = None
    # Other transactions categorized by the new rule
    applied_count: int = 0


class ListCategories:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self) -> list[Category]:
        with self._uow as uow:
            return sorted(uow.categories.list_all(), key=lambda c: c.path)


class ListReviewQueue:
    """AI suggestions below the confidence threshold, waiting for the user."""

    def __init__(self, uow: UnitOfWork, *, confidence_threshold: Decimal) -> None:
        self._uow = uow
        self._threshold = confidence_threshold

    def execute(self, *, limit: int = 50, offset: int = 0) -> ReviewPage:
        with self._uow as uow:
            repo = uow.transaction_categories
            assignments = repo.pending_review(
                self._threshold, limit=limit, offset=offset
            )
            transactions = uow.transactions.get_many(
                [a.transaction_id for a in assignments]
            )
            categories = {c.id: c for c in uow.categories.list_all()}
            items = [
                _review_item(
                    transactions[a.transaction_id], a, categories[a.category_id]
                )
                for a in assignments
            ]
            return ReviewPage(repo.count_pending_review(self._threshold), items)


class ConfirmCategory:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, transaction_id: int) -> CategoryAssignment:
        with self._uow as uow:
            if uow.transactions.get(transaction_id) is None:
                raise _not_found(transaction_id)
            assignment = uow.transaction_categories.get(transaction_id)
            if assignment is None:
                raise NotCategorizedError(
                    f"Transaction {transaction_id} has no category to confirm"
                )
            assignment.confirm()
            category = uow.categories.get(assignment.category_id)
            if category is None:  # pragma: no cover - guaranteed by the foreign key
                raise CategoryNotFoundError(f"Category {assignment.category_id} gone")
            uow.commit()
            return CategoryAssignment.of(assignment, category)


class CorrectCategory:
    """Set the category chosen by the user, optionally creating a rule from it.

    The new rule is applied at once to uncategorized transactions and to
    unconfirmed AI suggestions; other rules and confirmed categories are kept.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(
        self, transaction_id: int, category_id: int, *, rule: NewRule | None = None
    ) -> CorrectionResult:
        with self._uow as uow:
            transaction = uow.transactions.get(transaction_id)
            if transaction is None:
                raise _not_found(transaction_id)
            category = uow.categories.get(category_id)
            if category is None:
                raise CategoryNotFoundError(f"Category {category_id} not found")

            assignment = uow.transaction_categories.get(transaction.id)
            if assignment is None:
                assignment = TransactionCategory.manual(transaction.id, category.id)
                uow.transaction_categories.add(assignment)
            else:
                assignment.correct(category.id)

            new_rule: CategoryRule | None = None
            applied = 0
            if rule is not None:
                new_rule = CategoryRule.create(
                    category_id=category.id,
                    field=rule.field,
                    match_type=rule.match_type,
                    pattern=rule.pattern,
                    priority=rule.priority,
                )
                uow.category_rules.add(new_rule)
                applied = _apply_new_rule(uow, new_rule)
            uow.commit()
            return CorrectionResult(
                CategoryAssignment.of(assignment, category),
                rule_id=new_rule.id if new_rule is not None else None,
                applied_count=applied,
            )


def _not_found(transaction_id: int) -> TransactionNotFoundError:
    return TransactionNotFoundError(f"Transaction {transaction_id} not found")


def _apply_new_rule(uow: UnitOfWork, rule: CategoryRule) -> int:
    applied = 0
    for transaction in uow.transactions.list_uncategorized():
        if rule.matches(transaction):
            uow.transaction_categories.add(
                TransactionCategory.by_rule(transaction.id, rule)
            )
            applied += 1

    suggestions: Sequence[TransactionCategory] = (
        uow.transaction_categories.list_unconfirmed_ai()
    )
    transactions = uow.transactions.get_many([a.transaction_id for a in suggestions])
    for assignment in suggestions:
        transaction = transactions.get(assignment.transaction_id)
        if (
            transaction is not None
            and assignment.replaceable_by_rule
            and rule.matches(transaction)
        ):
            assignment.assign_rule(rule)
            applied += 1
    return applied


def _review_item(
    transaction: Transaction, assignment: TransactionCategory, category: Category
) -> ReviewItem:
    return ReviewItem(
        transaction_id=transaction.id,
        booking_date=transaction.booking_date,
        amount=transaction.amount,
        currency=transaction.currency,
        description=transaction.description,
        counterparty=transaction.counterparty,
        category_id=category.id,
        category_path=category.path,
        confidence=assignment.confidence,
    )
