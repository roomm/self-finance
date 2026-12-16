"""Translation between domain entities and ORM models, with change tracking.

Domain entities are plain dataclasses that know nothing about the database.
`EntityTracker` keeps, for one session, which model backs each entity (an
identity map), so:

- loading the same row twice returns the same entity;
- changes made to entities are copied to their models before every query and
  commit (the domain equivalent of SQLAlchemy's autoflush);
- after a rollback, entities are restored to their stored state.
"""

import dataclasses
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import inspect
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import ObjectDeletedError

from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    SyncRun,
    Transaction,
)
from bank_poc.domain.budgeting import Budget, Goal
from bank_poc.domain.categories import Category, CategoryRule, TransactionCategory
from bank_poc.domain.settings import AISettings
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    AISettingsModel,
    BankAuthRequestModel,
    BankSessionModel,
    Base,
    BudgetModel,
    CategoryModel,
    CategoryRuleModel,
    GoalModel,
    SyncRunModel,
    TransactionCategoryModel,
    TransactionModel,
)

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


class EntityMapping[E: DataclassInstance, M: Base]:
    """Entity fields map to model attributes of the same name.

    `relations` are references to other mapped entities (many-to-one); every
    other field except `id` is copied as a value. Entities without an `id`
    field are identified by other columns (e.g. a foreign key).
    """

    def __init__(
        self, entity: type[E], model: type[M], *, relations: Sequence[str] = ()
    ) -> None:
        self.entity = entity
        self.model = model
        self.relations = tuple(relations)
        self.has_id = any(f.name == "id" for f in dataclasses.fields(entity))
        self.values = tuple(
            f.name
            for f in dataclasses.fields(entity)
            if f.name != "id" and f.name not in self.relations
        )
        self.init_fields = frozenset(
            f.name for f in dataclasses.fields(entity) if f.init
        )


BANK_SESSIONS = EntityMapping(BankSession, BankSessionModel)
AUTH_REQUESTS = EntityMapping(BankAuthRequest, BankAuthRequestModel)
ACCOUNTS = EntityMapping(Account, AccountModel, relations=["bank_session"])
TRANSACTIONS = EntityMapping(Transaction, TransactionModel)
SYNC_RUNS = EntityMapping(SyncRun, SyncRunModel)
CATEGORIES = EntityMapping(Category, CategoryModel, relations=["parent"])
CATEGORY_RULES = EntityMapping(CategoryRule, CategoryRuleModel)
TRANSACTION_CATEGORIES = EntityMapping(
    TransactionCategory, TransactionCategoryModel, relations=["rule"]
)
BUDGETS = EntityMapping(Budget, BudgetModel)
GOALS = EntityMapping(Goal, GoalModel)
AI_SETTINGS = EntityMapping(AISettings, AISettingsModel)

_MAPPINGS: Sequence[EntityMapping[Any, Any]] = (
    BANK_SESSIONS,
    AUTH_REQUESTS,
    ACCOUNTS,
    TRANSACTIONS,
    SYNC_RUNS,
    CATEGORIES,
    CATEGORY_RULES,
    TRANSACTION_CATEGORIES,
    BUDGETS,
    GOALS,
    AI_SETTINGS,
)
_BY_ENTITY: dict[type, EntityMapping[Any, Any]] = {m.entity: m for m in _MAPPINGS}
_BY_MODEL: dict[type, EntityMapping[Any, Any]] = {m.model: m for m in _MAPPINGS}


class EntityTracker:
    """Identity map between the entities and models of one session."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._models: dict[Any, Base] = {}
        self._entities: dict[Base, Any] = {}

    def add(self, entity: object) -> None:
        """Persist a new entity (and the new entities it references)."""
        if entity in self._models:
            return
        mapping = _BY_ENTITY[type(entity)]
        model = mapping.model()
        self._register(entity, model)
        self._to_model(mapping, entity, model)
        self.session.add(model)

    def delete(self, entity: object) -> None:
        self.session.delete(self._models[entity])

    def load[E: DataclassInstance](
        self, mapping: EntityMapping[E, Any], model: Base
    ) -> E:
        """The entity for a loaded model; created on first access."""
        entity = self._entities.get(model)
        if entity is None:
            entity = self._new_entity(mapping, model)
        return cast(E, entity)

    def load_all[E: DataclassInstance](
        self, mapping: EntityMapping[E, Any], models: Iterable[Base]
    ) -> list[E]:
        return [self.load(mapping, model) for model in models]

    def flush(self) -> None:
        """Write entity changes to the database (inside the transaction)."""
        for entity, model in list(self._models.items()):
            state = inspect(model)
            if state.persistent or state.pending:
                self._to_model(_BY_ENTITY[type(entity)], entity, model)
        self.session.flush()
        for entity, model in self._models.items():
            if _BY_ENTITY[type(entity)].has_id:
                # Assigned by the database on insert
                entity.id = cast(Any, model).id

    def commit(self) -> None:
        self.flush()
        self.session.commit()
        self._forget_detached()

    def rollback(self) -> None:
        """Discard uncommitted changes: entities get their stored state back."""
        self.session.rollback()
        for entity, model in list(self._models.items()):
            state = inspect(model)
            if not state.persistent:
                # Added in the discarded transaction (or deleted meanwhile)
                self._unregister(entity, model)
                continue
            try:
                self._to_entity(_BY_ENTITY[type(entity)], model, entity)
            except ObjectDeletedError:
                self._unregister(entity, model)

    def _register(self, entity: object, model: Base) -> None:
        self._models[entity] = model
        self._entities[model] = entity

    def _unregister(self, entity: object, model: Base) -> None:
        del self._models[entity]
        del self._entities[model]

    def _forget_detached(self) -> None:
        for entity, model in list(self._models.items()):
            if inspect(model).detached:
                self._unregister(entity, model)

    def _model_of(self, entity: object | None) -> Base | None:
        if entity is None:
            return None
        self.add(entity)
        return self._models[entity]

    def _entity_of(self, model: Base | None) -> object | None:
        if model is None:
            return None
        return self.load(_BY_MODEL[type(model)], model)

    def _to_model(
        self, mapping: EntityMapping[Any, Any], entity: object, model: Base
    ) -> None:
        # Only assign changed values so unchanged rows are not updated
        for name in mapping.values:
            value = getattr(entity, name)
            if getattr(model, name) != value:
                setattr(model, name, value)
        for name in mapping.relations:
            related = self._model_of(getattr(entity, name))
            if getattr(model, name) is not related:
                setattr(model, name, related)

    def _new_entity(self, mapping: EntityMapping[Any, Any], model: Base) -> object:
        data = {name: getattr(model, name) for name in mapping.values}
        for name in mapping.relations:
            data[name] = self._entity_of(getattr(model, name))
        entity = mapping.entity(
            **{k: v for k, v in data.items() if k in mapping.init_fields}
        )
        for name, value in data.items():
            if name not in mapping.init_fields:
                setattr(entity, name, value)
        if mapping.has_id:
            entity.id = cast(Any, model).id
        self._register(entity, model)
        return entity

    def _to_entity(
        self, mapping: EntityMapping[Any, Any], model: Base, entity: object
    ) -> None:
        for name in mapping.values:
            setattr(entity, name, getattr(model, name))
        for name in mapping.relations:
            setattr(entity, name, self._entity_of(getattr(model, name)))
