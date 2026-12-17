"""Categorization: rules first, then AI suggestions, and the manual review of
those suggestions (confirm or correct them)."""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import batched

from bank_poc.application.errors import (
    CategoryNotFoundError,
    NotCategorizedError,
    TransactionNotFoundError,
)
from bank_poc.application.ports.classifier import (
    CategoryOption,
    ClassificationExample,
    ClassificationItem,
    ClassifierError,
    Suggestion,
    TransactionClassifier,
)
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import apply_rule
from bank_poc.domain.banking import Transaction
from bank_poc.domain.categories import (
    Category,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    RuleSet,
    TransactionCategory,
    leaf_categories,
    normalize_text,
)
from bank_poc.domain.privacy import Redactor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CategorizationResult:
    by_rules: int = 0
    by_ai: int = 0
    # AI suggestions below the confidence threshold
    pending_review: int = 0
    # Why the AI step stopped early (the remaining transactions stay uncategorized)
    ai_error: str | None = None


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

    @classmethod
    def of(
        cls,
        transaction: Transaction,
        assignment: TransactionCategory,
        category: Category,
    ) -> ReviewItem:
        return cls(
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


class CategorizationUseCases:
    def __init__(
        self,
        uow: UnitOfWork,
        classifier: TransactionClassifier | None,
        *,
        confidence_threshold: Decimal,
        batch_size: int = 20,
        example_count: int = 20,
        redact_terms: Iterable[str] = (),
    ) -> None:
        self._uow = uow
        self._classifier = classifier
        self._threshold = confidence_threshold
        self._batch_size = batch_size
        self._example_count = example_count
        self._redact = Redactor(redact_terms)

    @property
    def ai_enabled(self) -> bool:
        return self._classifier is not None

    def categorize(
        self,
        *,
        use_ai: bool = True,
        ai_ids: Sequence[int] | None = None,
        ai_limit: int | None = None,
    ) -> CategorizationResult:
        """Apply the rules to every uncategorized transaction, then ask the AI.

        The AI only sees transactions no rule matched; `ai_ids` restricts it
        further (e.g. to the ones a sync just inserted) and `ai_limit` caps how
        many are sent. Confirmed and manual categories are never changed.
        """
        with self._uow as uow:
            by_rules = self._apply_rules(uow)
            uow.commit()
            if (
                not use_ai
                or self._classifier is None
                or (ai_ids is not None and not ai_ids)
            ):
                return CategorizationResult(by_rules=by_rules)
            result = self._apply_ai(uow, self._classifier, ai_ids, ai_limit)
        return CategorizationResult(
            by_rules=by_rules,
            by_ai=result.by_ai,
            pending_review=result.pending_review,
            ai_error=result.ai_error,
        )

    def review_queue(self, *, limit: int = 50, offset: int = 0) -> ReviewPage:
        """AI suggestions below the confidence threshold, waiting for the user."""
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
                ReviewItem.of(
                    transactions[a.transaction_id], a, categories[a.category_id]
                )
                for a in assignments
            ]
            return ReviewPage(repo.count_pending_review(self._threshold), items)

    def confirm(self, transaction_id: int) -> CategoryAssignment:
        with self._uow as uow:
            if uow.transactions.get(transaction_id) is None:
                raise self._not_found(transaction_id)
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

    def correct(
        self, transaction_id: int, category_id: int, *, rule: NewRule | None = None
    ) -> CorrectionResult:
        """Set the category chosen by the user, optionally creating a rule from it.

        The new rule is applied at once to uncategorized transactions and to
        unconfirmed AI suggestions; other rules and confirmed categories are kept.
        """
        with self._uow as uow:
            transaction = uow.transactions.get(transaction_id)
            if transaction is None:
                raise self._not_found(transaction_id)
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
                applied = apply_rule(uow, new_rule)
            uow.commit()
            return CorrectionResult(
                CategoryAssignment.of(assignment, category),
                rule_id=new_rule.id if new_rule is not None else None,
                applied_count=applied,
            )

    def _apply_rules(self, uow: UnitOfWork) -> int:
        rules = RuleSet(uow.category_rules.list_active())
        if not rules:
            return 0
        count = 0
        for transaction in uow.transactions.list_uncategorized():
            rule = rules.match(transaction)
            if rule is not None:
                uow.transaction_categories.add(
                    TransactionCategory.by_rule(transaction.id, rule)
                )
                count += 1
        if count:
            logger.info("Rules categorized %d transactions", count)
        return count

    def _apply_ai(
        self,
        uow: UnitOfWork,
        classifier: TransactionClassifier,
        ids: Sequence[int] | None,
        limit: int | None,
    ) -> CategorizationResult:
        pending = uow.transactions.list_uncategorized(ids=ids, limit=limit)
        if not pending:
            return CategorizationResult()
        options = [
            CategoryOption(c.id, c.path, c.kind)
            for c in leaf_categories(uow.categories.list_all())
        ]
        valid_ids = {option.id for option in options}
        examples = self._examples(uow, valid_ids)
        # Do not hold a database transaction open while waiting for the model
        uow.commit()

        by_ai = pending_review = 0
        error: str | None = None
        for batch in batched(pending, self._batch_size, strict=False):
            items = [self._item(ref, t) for ref, t in enumerate(batch, start=1)]
            try:
                suggestions = classifier.classify(
                    items, categories=options, examples=examples
                )
            except ClassifierError as exc:
                logger.warning("AI categorization stopped: %s", exc)
                error = str(exc)
                break
            for transaction, suggestion in self._pair(batch, suggestions, valid_ids):
                assignment = TransactionCategory.by_ai(
                    transaction.id, suggestion.category_id, suggestion.confidence
                )
                uow.transaction_categories.add(assignment)
                by_ai += 1
                pending_review += assignment.needs_review(self._threshold)
            uow.commit()
        logger.info(
            "AI categorized %d of %d transactions (%d to review)",
            by_ai,
            len(pending),
            pending_review,
        )
        return CategorizationResult(
            by_ai=by_ai, pending_review=pending_review, ai_error=error
        )

    def _item(self, ref: int, transaction: Transaction) -> ClassificationItem:
        return ClassificationItem(
            ref=ref,
            description=self._redact(transaction.description),
            amount=transaction.amount,
            currency=transaction.currency,
            date=transaction.booking_date or transaction.value_date,
        )

    def _examples(
        self, uow: UnitOfWork, valid_ids: set[int]
    ) -> list[ClassificationExample]:
        if self._example_count <= 0:
            return []
        # Fetch extra rows: some are skipped as duplicates
        confirmed = [
            a
            for a in uow.transaction_categories.list_confirmed(self._example_count * 3)
            if a.category_id in valid_ids
        ]
        transactions = uow.transactions.get_many([a.transaction_id for a in confirmed])
        examples: list[ClassificationExample] = []
        seen: set[str] = set()
        for assignment in confirmed:
            transaction = transactions.get(assignment.transaction_id)
            if transaction is None:
                continue
            description = self._redact(transaction.description)
            key = normalize_text(description)
            if key in seen:
                continue
            seen.add(key)
            examples.append(
                ClassificationExample(
                    description, transaction.amount, assignment.category_id
                )
            )
            if len(examples) == self._example_count:
                break
        return examples

    @staticmethod
    def _pair(
        batch: Sequence[Transaction],
        suggestions: Iterable[Suggestion],
        valid_ids: set[int],
    ) -> Iterable[tuple[Transaction, Suggestion]]:
        """Valid suggestions with their transaction (bad or repeated refs are
        skipped)."""
        used: set[int] = set()
        for suggestion in suggestions:
            if (
                1 <= suggestion.ref <= len(batch)
                and suggestion.ref not in used
                and suggestion.category_id in valid_ids
            ):
                used.add(suggestion.ref)
                yield batch[suggestion.ref - 1], suggestion

    @staticmethod
    def _not_found(transaction_id: int) -> TransactionNotFoundError:
        return TransactionNotFoundError(f"Transaction {transaction_id} not found")
