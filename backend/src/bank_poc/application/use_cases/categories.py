"""Create, change and delete categories."""

from dataclasses import dataclass

from bank_poc.application.errors import (
    CategoryInUseError,
    CategoryNotFoundError,
    DuplicateError,
    InvalidInputError,
)
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.categories import Category, CategoryKind, CategoryTree


@dataclass(frozen=True)
class CategoryChanges:
    name: str
    parent_id: int | None = None
    # Defaults to the parent's kind
    kind: CategoryKind | None = None


@dataclass(frozen=True)
class DeletedCategory:
    # Moved to the category given to reassign them to
    moved_transactions: int
    moved_rules: int


class CategoryUseCases:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_all(self) -> list[Category]:
        with self._uow as uow:
            return sorted(uow.categories.list_all(), key=lambda c: c.path)

    def get(self, category_id: int) -> Category:
        with self._uow as uow:
            return self._category(CategoryTree(uow.categories.list_all()), category_id)

    def create(self, changes: CategoryChanges) -> Category:
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            parent = self._parent(tree, changes.parent_id)
            category = Category.create(changes.name, kind=changes.kind, parent=parent)
            self._check_unique(tree, category.name, parent)
            uow.categories.add(category)
            uow.commit()
            return category

    def update(self, category_id: int, changes: CategoryChanges) -> Category:
        """Rename, move or change the kind of a category.

        A new kind applies to its subcategories too, and must match the kind of
        the parent. Expense categories with budgets keep their kind.
        """
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            category = self._category(tree, category_id)
            parent = self._parent(tree, changes.parent_id)
            kind = changes.kind or (parent.kind if parent else category.kind)
            if kind != category.kind:
                subtree = tree.descendant_ids(category)
                if any(b.category_id in subtree for b in uow.budgets.list_all()):
                    raise CategoryInUseError(
                        "The category or its subcategories have budgets: "
                        "delete them before changing the kind"
                    )
            tree.change(category, name=changes.name, kind=kind, parent=parent)
            self._check_unique(tree, category.name, parent, exclude=category)
            uow.commit()
            return category

    def delete(
        self, category_id: int, *, reassign_to: int | None = None
    ) -> DeletedCategory:
        """Delete a category without subcategories, and its budgets.

        A category with transactions needs another one to move them and its
        rules to (the way each transaction was categorized is kept); otherwise
        its rules are deleted too.
        """
        with self._uow as uow:
            tree = CategoryTree(uow.categories.list_all())
            category = self._category(tree, category_id)
            if tree.children(category):
                raise CategoryInUseError(
                    f"Category {category.path!r} has subcategories: "
                    "delete or move them first"
                )
            target: Category | None = None
            if reassign_to is not None:
                target = tree.get(reassign_to)
                if target is None or target is category:
                    raise InvalidInputError(
                        f"Category {reassign_to} cannot receive the transactions"
                    )

            assignments = uow.transaction_categories.list_by_category(category.id)
            rules = uow.category_rules.list_by_category(category.id)
            if target is None:
                if assignments:
                    raise CategoryInUseError(
                        f"Category {category.path!r} has {len(assignments)} "
                        "transactions: choose a category to move them to"
                    )
                moved_rules = 0
            else:
                for assignment in assignments:
                    assignment.move_to_category(target.id)
                for rule in rules:
                    rule.move_to_category(target.id)
                moved_rules = len(rules)
            uow.categories.delete(category)
            uow.commit()
            return DeletedCategory(
                moved_transactions=len(assignments) if target else 0,
                moved_rules=moved_rules,
            )

    @staticmethod
    def _category(tree: CategoryTree, category_id: int) -> Category:
        category = tree.get(category_id)
        if category is None:
            raise CategoryNotFoundError(f"Category {category_id} not found")
        return category

    @staticmethod
    def _parent(tree: CategoryTree, parent_id: int | None) -> Category | None:
        if parent_id is None:
            return None
        parent = tree.get(parent_id)
        if parent is None:
            raise InvalidInputError(f"Parent category {parent_id} not found")
        return parent

    @staticmethod
    def _check_unique(
        tree: CategoryTree,
        name: str,
        parent: Category | None,
        exclude: Category | None = None,
    ) -> None:
        if tree.find_sibling(name, parent, exclude=exclude) is not None:
            where = f"under {parent.path}" if parent is not None else "at the top level"
            raise DuplicateError(f"A category named {name!r} already exists {where}")
