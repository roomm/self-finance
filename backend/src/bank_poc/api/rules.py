"""Categorization rules."""

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from bank_poc.api.deps import (
    CreateRuleDep,
    DeleteRuleDep,
    GetRuleDep,
    ListRulesDep,
    PreviewRuleDep,
    UpdateRuleDep,
)
from bank_poc.api.schemas import TransactionOut, transaction_out
from bank_poc.application.use_cases.manage_rules import (
    RuleInput,
    RuleView,
    SavedRule,
)
from bank_poc.domain.categories import PATTERN_MAX_LENGTH, RuleField, RuleMatchType

router = APIRouter(prefix="/api", tags=["rules"])


class CategoryRuleIn(BaseModel):
    category_id: int
    pattern: str = Field(min_length=1, max_length=PATTERN_MAX_LENGTH)
    field: RuleField = RuleField.DESCRIPTION
    match_type: RuleMatchType = RuleMatchType.CONTAINS
    # Lower runs first
    priority: int = Field(100, ge=0, le=10_000)
    is_active: bool = True


class CategoryRuleOut(BaseModel):
    id: int
    category_id: int
    category_path: str
    pattern: str
    field: RuleField
    match_type: RuleMatchType
    priority: int
    is_active: bool


class SavedCategoryRuleOut(BaseModel):
    rule: CategoryRuleOut
    # Transactions categorized by the rule as a result of the change
    applied_count: int


class RulePreviewIn(BaseModel):
    pattern: str = Field(min_length=1, max_length=PATTERN_MAX_LENGTH)
    field: RuleField = RuleField.DESCRIPTION
    match_type: RuleMatchType = RuleMatchType.CONTAINS


class RulePreviewOut(BaseModel):
    # Transactions the rule matches
    total: int
    # Of those, the ones it would categorize (uncategorized or unconfirmed AI)
    applicable: int
    # The newest matching transactions
    sample: list[TransactionOut]


def _rule_out(view: RuleView | SavedRule) -> CategoryRuleOut:
    rule = view.rule
    return CategoryRuleOut(
        id=rule.id,
        category_id=rule.category_id,
        category_path=view.category.path,
        pattern=rule.pattern,
        field=rule.field,
        match_type=rule.match_type,
        priority=rule.priority,
        is_active=rule.is_active,
    )


def _saved_out(saved: SavedRule) -> SavedCategoryRuleOut:
    return SavedCategoryRuleOut(
        rule=_rule_out(saved), applied_count=saved.applied_count
    )


def _input(body: CategoryRuleIn) -> RuleInput:
    return RuleInput(
        category_id=body.category_id,
        pattern=body.pattern,
        field=body.field,
        match_type=body.match_type,
        priority=body.priority,
        is_active=body.is_active,
    )


@router.get("/rules")
def list_rules(
    list_all: ListRulesDep, category_id: int | None = Query(None)
) -> list[CategoryRuleOut]:
    """Rules in evaluation order (priority, then age)."""
    return [_rule_out(view) for view in list_all.execute(category_id=category_id)]


@router.post("/rules/preview")
def preview_rule(body: RulePreviewIn, preview: PreviewRuleDep) -> RulePreviewOut:
    """Which transactions a rule would match, without saving it."""
    result = preview.execute(
        pattern=body.pattern, field=body.field, match_type=body.match_type
    )
    return RulePreviewOut(
        total=result.total,
        applicable=result.applicable,
        sample=[transaction_out(view) for view in result.sample],
    )


@router.get("/rules/{rule_id}")
def get_rule(rule_id: int, get: GetRuleDep) -> CategoryRuleOut:
    return _rule_out(get.execute(rule_id))


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_rule(body: CategoryRuleIn, create: CreateRuleDep) -> SavedCategoryRuleOut:
    """An active rule categorizes the matching transactions at once."""
    return _saved_out(create.execute(_input(body)))


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: int, body: CategoryRuleIn, update: UpdateRuleDep
) -> SavedCategoryRuleOut:
    """An active rule is applied again; the transactions it categorized (and
    were not confirmed) follow it to its new category."""
    return _saved_out(update.execute(rule_id, _input(body)))


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, delete: DeleteRuleDep) -> None:
    """The transactions it categorized keep their category."""
    delete.execute(rule_id)
