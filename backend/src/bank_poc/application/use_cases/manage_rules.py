"""Categorization rules: list, create, change, delete and preview them."""

from dataclasses import dataclass

from bank_poc.application.errors import InvalidInputError, RuleNotFoundError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import apply_rule
from bank_poc.application.use_cases.transactions import (
    TransactionView,
    transaction_views,
)
from bank_poc.domain.categories import (
    Category,
    CategoryRule,
    CategoryTree,
    RuleField,
    RuleMatchType,
)

PREVIEW_SAMPLE_SIZE = 20
# Not stored: previews only match texts
_PREVIEW_CATEGORY_ID = 0


@dataclass(frozen=True)
class RuleInput:
    category_id: int
    pattern: str
    field: RuleField = RuleField.DESCRIPTION
    match_type: RuleMatchType = RuleMatchType.CONTAINS
    priority: int = 100
    is_active: bool = True


@dataclass(frozen=True)
class RuleView:
    rule: CategoryRule
    category: Category


@dataclass(frozen=True)
class SavedRule:
    rule: CategoryRule
    category: Category
    # Transactions categorized by the rule as a result of the change
    applied_count: int


@dataclass(frozen=True)
class RulePreview:
    # Transactions the rule matches
    total: int
    # Of those, the ones it would categorize (uncategorized or unconfirmed AI)
    applicable: int
    # The newest matching transactions
    sample: list[TransactionView]


def _category(tree: CategoryTree, category_id: int) -> Category:
    category = tree.get(category_id)
    if category is None:
        raise InvalidInputError(f"Category {category_id} not found")
    return category


def _rule(uow: UnitOfWork, rule_id: int) -> CategoryRule:
    rule = uow.category_rules.get(rule_id)
    if rule is None:
        raise RuleNotFoundError(f"Rule {rule_id} not found")
    return rule


def _view(tree: CategoryTree, rule: CategoryRule) -> RuleView:
    category = tree.get(rule.category_id)
    if category is None:  # pragma: no cover - guaranteed by the foreign key
        raise InvalidInputError(f"Category {rule.category_id} not found")
    return RuleView(rule, category)


class ListRules:
    """Rules in evaluation order, optionally of one category."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, *, category_id: int | None = None) -> list[RuleView]:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            rules = (
                uow.category_rules.list_all()
                if category_id is None
                else uow.category_rules.list_by_category(category_id)
            )
            return [_view(tree, rule) for rule in rules]


class GetRule:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, rule_id: int) -> RuleView:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            return _view(tree, _rule(uow, rule_id))


class CreateRule:
    """An active rule is applied at once (see `apply_rule`)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, data: RuleInput) -> SavedRule:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            category = _category(tree, data.category_id)
            rule = CategoryRule.create(
                category_id=category.id,
                field=data.field,
                match_type=data.match_type,
                pattern=data.pattern,
                priority=data.priority,
            )
            rule.is_active = data.is_active
            uow.category_rules.add(rule)
            applied = apply_rule(uow, rule) if rule.is_active else 0
            uow.commit()
            return SavedRule(rule, category, applied)


class UpdateRule:
    """Change a rule; an active rule is applied again.

    Transactions it categorized (and the user has not confirmed) follow it to
    its new category.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, rule_id: int, data: RuleInput) -> SavedRule:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            rule = _rule(uow, rule_id)
            category = _category(tree, data.category_id)
            moved = rule.category_id != category.id
            rule.update(
                category_id=category.id,
                field=data.field,
                match_type=data.match_type,
                pattern=data.pattern,
                priority=data.priority,
                is_active=data.is_active,
            )
            applied = 0
            if moved:
                for assignment in uow.transaction_categories.list_by_rule(rule.id):
                    if not assignment.confirmed:
                        assignment.assign_rule(rule)
                        applied += 1
            if rule.is_active:
                applied += apply_rule(uow, rule)
            uow.commit()
            return SavedRule(rule, category, applied)


class DeleteRule:
    """Transactions categorized by the rule keep their category."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, rule_id: int) -> None:
        with self._uow as uow:
            rule = _rule(uow, rule_id)
            for assignment in uow.transaction_categories.list_by_rule(rule.id):
                assignment.forget_rule()
            uow.category_rules.delete(rule)
            uow.commit()


class PreviewRule:
    """Which transactions a rule would match, without saving it."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(
        self,
        *,
        pattern: str,
        field: RuleField = RuleField.DESCRIPTION,
        match_type: RuleMatchType = RuleMatchType.CONTAINS,
        sample_size: int = PREVIEW_SAMPLE_SIZE,
    ) -> RulePreview:
        rule = CategoryRule.create(
            category_id=_PREVIEW_CATEGORY_ID,
            field=field,
            match_type=match_type,
            pattern=pattern,
        )
        with self._uow as uow:
            matched = [
                text.id
                for text in uow.transactions.list_texts()
                if rule.matches_values(text.description, text.counterparty)
            ]
            assignments = uow.transaction_categories.get_many(matched)
            applicable = sum(
                1
                for transaction_id in matched
                if (assignment := assignments.get(transaction_id)) is None
                or assignment.replaceable_by_rule
            )
            sample_ids = matched[:sample_size]
            found = uow.transactions.get_many(sample_ids)
            tree = CategoryTree(uow.categories.list_all())
            sample = transaction_views(
                uow, [found[i] for i in sample_ids if i in found], tree
            )
            return RulePreview(len(matched), applicable, sample)
