"""Search and export transactions with their categories."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bank_poc.application.errors import InvalidInputError
from bank_poc.application.ports.repositories import TransactionQuery
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import Transaction, TransactionStatus
from bank_poc.domain.categories import (
    CategoryKind,
    CategorySource,
    CategoryTree,
    TransactionCategory,
)

TEXT_FILTER_MAX_LENGTH = 200


@dataclass(frozen=True)
class TransactionFilters:
    date_from: date | None = None
    date_to: date | None = None
    account_id: int | None = None
    # Includes its subcategories
    category_id: int | None = None
    uncategorized: bool = False
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    text: str | None = None


@dataclass(frozen=True)
class AssignedCategory:
    id: int
    path: str
    kind: CategoryKind
    source: CategorySource
    confidence: Decimal | None
    confirmed: bool


@dataclass(frozen=True)
class TransactionView:
    id: int
    account_id: int
    status: TransactionStatus
    booking_date: date | None
    value_date: date | None
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None
    balance_after: Decimal | None
    category: AssignedCategory | None

    @classmethod
    def of(
        cls,
        transaction: Transaction,
        assignment: TransactionCategory | None,
        tree: CategoryTree,
    ) -> TransactionView:
        category = tree.get(assignment.category_id) if assignment else None
        assigned = (
            AssignedCategory(
                id=category.id,
                path=category.path,
                kind=category.kind,
                source=assignment.source,
                confidence=assignment.confidence,
                confirmed=assignment.confirmed,
            )
            if assignment is not None and category is not None
            else None
        )
        return cls(
            id=transaction.id,
            account_id=transaction.account_id,
            status=transaction.status,
            booking_date=transaction.booking_date,
            value_date=transaction.value_date,
            amount=transaction.amount,
            currency=transaction.currency,
            description=transaction.description,
            counterparty=transaction.counterparty,
            balance_after=transaction.balance_after,
            category=assigned,
        )


@dataclass(frozen=True)
class TransactionPage:
    total: int
    items: list[TransactionView]


def transaction_views(
    uow: UnitOfWork, transactions: Sequence[Transaction], tree: CategoryTree
) -> list[TransactionView]:
    """The transactions with their categories (also used by rule previews)."""
    assignments = uow.transaction_categories.get_many([t.id for t in transactions])
    return [
        TransactionView.of(transaction, assignments.get(transaction.id), tree)
        for transaction in transactions
    ]


class TransactionUseCases:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def search(
        self, filters: TransactionFilters, *, limit: int = 50, offset: int = 0
    ) -> TransactionPage:
        """A page of the transactions matching the filters, newest first."""
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            query = self._query(filters, tree)
            found = uow.transactions.search(query, limit=limit, offset=offset)
            return TransactionPage(
                total=uow.transactions.count(query),
                items=transaction_views(uow, found, tree),
            )

    def export(self, filters: TransactionFilters) -> list[TransactionView]:
        """Every transaction matching the filters, newest first."""
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            found = uow.transactions.search(self._query(filters, tree), limit=None)
            return transaction_views(uow, found, tree)

    @staticmethod
    def _query(filters: TransactionFilters, tree: CategoryTree) -> TransactionQuery:
        if (
            filters.date_from
            and filters.date_to
            and filters.date_to < filters.date_from
        ):
            raise InvalidInputError("date_to is before date_from")
        if (
            filters.min_amount is not None
            and filters.max_amount is not None
            and filters.max_amount < filters.min_amount
        ):
            raise InvalidInputError("max_amount is below min_amount")
        category_ids: frozenset[int] | None = None
        if filters.category_id is not None:
            if filters.uncategorized:
                raise InvalidInputError(
                    "Filter by a category or by uncategorized, not both"
                )
            category = tree.get(filters.category_id)
            if category is None:
                raise InvalidInputError(f"Category {filters.category_id} not found")
            category_ids = tree.descendant_ids(category)
        text = " ".join((filters.text or "").split()) or None
        if text is not None and len(text) > TEXT_FILTER_MAX_LENGTH:
            raise InvalidInputError(
                f"The text filter is longer than {TEXT_FILTER_MAX_LENGTH} characters"
            )
        return TransactionQuery(
            date_from=filters.date_from,
            date_to=filters.date_to,
            account_id=filters.account_id,
            category_ids=category_ids,
            uncategorized=filters.uncategorized,
            min_amount=filters.min_amount,
            max_amount=filters.max_amount,
            text=text,
        )
