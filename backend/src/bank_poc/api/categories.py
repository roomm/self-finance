"""Categories and the manual review of AI suggestions."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from bank_poc.api.deps import (
    ConfirmCategoryDep,
    CorrectCategoryDep,
    ListCategoriesDep,
    ListReviewQueueDep,
)
from bank_poc.application.errors import (
    CategoryNotFoundError,
    NotCategorizedError,
    TransactionNotFoundError,
)
from bank_poc.application.use_cases.review_categories import (
    CategoryAssignment,
    NewRule,
)
from bank_poc.domain.categories import (
    PATTERN_MAX_LENGTH,
    CategoryKind,
    CategorySource,
    RuleField,
    RuleMatchType,
)
from bank_poc.domain.errors import InvalidRuleError

router = APIRouter(prefix="/api", tags=["categories"])


class CategoryOut(BaseModel):
    id: int
    name: str
    path: str
    kind: CategoryKind
    parent_id: int | None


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


@router.get("/categories")
def list_categories(list_all: ListCategoriesDep) -> list[CategoryOut]:
    return [
        CategoryOut(
            id=category.id,
            name=category.name,
            path=category.path,
            kind=category.kind,
            parent_id=category.parent.id if category.parent is not None else None,
        )
        for category in list_all.execute()
    ]


@router.get("/review")
def review_queue(
    list_queue: ListReviewQueueDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ReviewPageOut:
    """AI suggestions below the confidence threshold, newest first."""
    return ReviewPageOut.model_validate(
        list_queue.execute(limit=limit, offset=offset), from_attributes=True
    )


@router.post("/transactions/{transaction_id}/category/confirm")
def confirm_category(
    transaction_id: int, confirm: ConfirmCategoryDep
) -> CategoryAssignmentOut:
    try:
        return _assignment_out(confirm.execute(transaction_id))
    except TransactionNotFoundError as exc:
        raise _transaction_not_found(exc) from exc
    except NotCategorizedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.put("/transactions/{transaction_id}/category")
def correct_category(
    transaction_id: int, body: CategoryCorrectionIn, correct: CorrectCategoryDep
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
        result = correct.execute(transaction_id, body.category_id, rule=rule)
    except TransactionNotFoundError as exc:
        raise _transaction_not_found(exc) from exc
    except (CategoryNotFoundError, InvalidRuleError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return CorrectionOut(
        assignment=_assignment_out(result.assignment),
        rule_id=result.rule_id,
        applied_count=result.applied_count,
    )
