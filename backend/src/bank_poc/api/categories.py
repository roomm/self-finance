"""Categories and the manual review of AI suggestions."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from bank_poc.api.deps import CategoriesDep, CategorizationDep
from bank_poc.api.schemas import CategoryOut, category_out
from bank_poc.application.errors import (
    CategoryNotFoundError,
    NotCategorizedError,
    TransactionNotFoundError,
)
from bank_poc.application.use_cases.categories import CategoryChanges
from bank_poc.application.use_cases.categorization import (
    CategoryAssignment,
    NewRule,
)
from bank_poc.domain.categories import (
    CATEGORY_NAME_MAX_LENGTH,
    PATTERN_MAX_LENGTH,
    CategoryKind,
    CategorySource,
    RuleField,
    RuleMatchType,
)
from bank_poc.domain.errors import InvalidRuleError

router = APIRouter(prefix="/api", tags=["categories"])


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=CATEGORY_NAME_MAX_LENGTH)
    # None for a top-level category
    parent_id: int | None = None
    # Required for a top-level category; a subcategory takes its parent's
    kind: CategoryKind | None = None


class DeletedCategoryOut(BaseModel):
    # Transactions and rules moved to the `reassign_to` category
    moved_transactions: int
    moved_rules: int


class ReviewItemOut(BaseModel):
    transaction_id: int
    booking_date: date | None
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None
    category_id: int
    category_path: str
    confidence: Decimal | None


class ReviewPageOut(BaseModel):
    total: int
    items: list[ReviewItemOut]


class CategoryAssignmentOut(BaseModel):
    transaction_id: int
    category_id: int
    category_path: str
    source: CategorySource
    confidence: Decimal | None
    confirmed: bool


class RuleIn(BaseModel):
    pattern: str = Field(min_length=1, max_length=PATTERN_MAX_LENGTH)
    field: RuleField = RuleField.DESCRIPTION
    match_type: RuleMatchType = RuleMatchType.CONTAINS
    priority: int = Field(100, ge=0, le=10_000)


class CategoryCorrectionIn(BaseModel):
    category_id: int
    # Also create a rule for similar transactions
    rule: RuleIn | None = None


class CorrectionOut(BaseModel):
    assignment: CategoryAssignmentOut
    rule_id: int | None
    applied_count: int


def _assignment_out(assignment: CategoryAssignment) -> CategoryAssignmentOut:
    return CategoryAssignmentOut.model_validate(assignment, from_attributes=True)


def _transaction_not_found(exc: TransactionNotFoundError) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


def _changes(body: CategoryIn) -> CategoryChanges:
    return CategoryChanges(name=body.name, parent_id=body.parent_id, kind=body.kind)


@router.get("/categories")
def list_categories(categories: CategoriesDep) -> list[CategoryOut]:
    return [category_out(category) for category in categories.list_all()]


@router.get("/categories/{category_id}")
def get_category(category_id: int, categories: CategoriesDep) -> CategoryOut:
    return category_out(categories.get(category_id))


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryIn, categories: CategoriesDep) -> CategoryOut:
    return category_out(categories.create(_changes(body)))


@router.put("/categories/{category_id}")
def update_category(
    category_id: int, body: CategoryIn, categories: CategoriesDep
) -> CategoryOut:
    """Rename or move a category; a new kind applies to its subcategories."""
    return category_out(categories.update(category_id, _changes(body)))


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: int,
    categories: CategoriesDep,
    reassign_to: int | None = Query(
        None, description="Category to move its transactions and rules to"
    ),
) -> DeletedCategoryOut:
    """Delete a category without subcategories; its budgets are deleted too."""
    result = categories.delete(category_id, reassign_to=reassign_to)
    return DeletedCategoryOut(
        moved_transactions=result.moved_transactions,
        moved_rules=result.moved_rules,
    )


@router.get("/review")
def review_queue(
    categorization: CategorizationDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ReviewPageOut:
    """AI suggestions below the confidence threshold, newest first."""
    return ReviewPageOut.model_validate(
        categorization.review_queue(limit=limit, offset=offset), from_attributes=True
    )


@router.post("/transactions/{transaction_id}/category/confirm")
def confirm_category(
    transaction_id: int, categorization: CategorizationDep
) -> CategoryAssignmentOut:
    try:
        return _assignment_out(categorization.confirm(transaction_id))
    except TransactionNotFoundError as exc:
        raise _transaction_not_found(exc) from exc
    except NotCategorizedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.put("/transactions/{transaction_id}/category")
def correct_category(
    transaction_id: int,
    body: CategoryCorrectionIn,
    categorization: CategorizationDep,
) -> CorrectionOut:
    """Set the category chosen by the user (and optionally create a rule)."""
    rule = (
        NewRule(
            pattern=body.rule.pattern,
            field=body.rule.field,
            match_type=body.rule.match_type,
            priority=body.rule.priority,
        )
        if body.rule is not None
        else None
    )
    try:
        result = categorization.correct(transaction_id, body.category_id, rule=rule)
    except TransactionNotFoundError as exc:
        raise _transaction_not_found(exc) from exc
    except (CategoryNotFoundError, InvalidRuleError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return CorrectionOut(
        assignment=_assignment_out(result.assignment),
        rule_id=result.rule_id,
        applied_count=result.applied_count,
    )
