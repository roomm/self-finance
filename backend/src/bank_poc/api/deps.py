"""Dependency wiring: builds the use cases with their adapters per request."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status

from bank_poc.application.clock import Today
from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.classifier import TransactionClassifier
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.use_cases.accounts import AccountUseCases
from bank_poc.application.use_cases.ai_settings import AISettingsUseCases
from bank_poc.application.use_cases.bank_connection import BankConnectionUseCases
from bank_poc.application.use_cases.budgets import BudgetUseCases
from bank_poc.application.use_cases.categories import CategoryUseCases
from bank_poc.application.use_cases.categorization import CategorizationUseCases
from bank_poc.application.use_cases.dashboard import DashboardUseCases
from bank_poc.application.use_cases.goals import GoalUseCases
from bank_poc.application.use_cases.rules import RuleUseCases
from bank_poc.application.use_cases.synchronization import SyncUseCases
from bank_poc.application.use_cases.transactions import TransactionUseCases
from bank_poc.composition import (
    ClassifierCache,
    build_categorizer,
    build_sync,
    load_effective_settings,
    local_today,
)
from bank_poc.config import Settings, get_settings
from bank_poc.infrastructure.enable_banking.client import (
    EnableBankingClient,
    EnableBankingError,
)
from bank_poc.infrastructure.enable_banking.gateway import EnableBankingGateway
from bank_poc.infrastructure.persistence import database
from bank_poc.infrastructure.persistence.unit_of_work import (
    SessionFactory,
    SqlAlchemyUnitOfWork,
)

SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_session_factory() -> SessionFactory:
    return database.get_sessionmaker()


def get_uow(
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
) -> UnitOfWork:
    return SqlAlchemyUnitOfWork(factory)


@lru_cache
def _bank_gateway() -> EnableBankingGateway:
    return EnableBankingGateway(EnableBankingClient.from_settings(get_settings()))


def get_bank_gateway() -> BankGateway:
    try:
        return _bank_gateway()
    except (EnableBankingError, OSError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, f"Bank connection unavailable: {exc}"
        ) from exc


UowDep = Annotated[UnitOfWork, Depends(get_uow)]
GatewayDep = Annotated[BankGateway, Depends(get_bank_gateway)]


def get_effective_settings(uow: UowDep, settings: SettingsDep) -> Settings:
    """The environment settings with the AI settings chosen in the app."""
    return load_effective_settings(uow, settings)


EffectiveSettingsDep = Annotated[Settings, Depends(get_effective_settings)]

_classifiers = ClassifierCache()


def get_classifier_cache() -> ClassifierCache:
    return _classifiers


ClassifierCacheDep = Annotated[ClassifierCache, Depends(get_classifier_cache)]


def get_classifier(
    settings: EffectiveSettingsDep, cache: ClassifierCacheDep
) -> TransactionClassifier | None:
    return cache.get(settings)


ClassifierDep = Annotated[TransactionClassifier | None, Depends(get_classifier)]


def get_today(settings: SettingsDep) -> Today:
    return local_today(settings)


TodayDep = Annotated[Today, Depends(get_today)]


def bank_connection(
    uow: UowDep, gateway: GatewayDep, settings: SettingsDep
) -> BankConnectionUseCases:
    return BankConnectionUseCases(
        uow, gateway, redirect_url=settings.enable_banking_redirect_url
    )


def accounts(uow: UowDep, settings: SettingsDep) -> AccountUseCases:
    return AccountUseCases(uow, consent_warning_days=settings.consent_warning_days)


def synchronization(
    uow: UowDep,
    gateway: GatewayDep,
    settings: EffectiveSettingsDep,
    classifier: ClassifierDep,
) -> SyncUseCases:
    return build_sync(uow, gateway, settings, classifier)


def categorization(
    uow: UowDep, settings: EffectiveSettingsDep, classifier: ClassifierDep
) -> CategorizationUseCases:
    return build_categorizer(uow, settings, classifier)


def categories(uow: UowDep) -> CategoryUseCases:
    return CategoryUseCases(uow)


def rules(uow: UowDep) -> RuleUseCases:
    return RuleUseCases(uow)


def transactions(uow: UowDep) -> TransactionUseCases:
    return TransactionUseCases(uow)


def dashboard(uow: UowDep, today: TodayDep) -> DashboardUseCases:
    return DashboardUseCases(uow, today=today)


def budgets(uow: UowDep, today: TodayDep) -> BudgetUseCases:
    return BudgetUseCases(uow, today=today)


def goals(uow: UowDep, today: TodayDep) -> GoalUseCases:
    return GoalUseCases(uow, today=today)


def ai_settings(uow: UowDep) -> AISettingsUseCases:
    return AISettingsUseCases(uow)


BankConnectionDep = Annotated[BankConnectionUseCases, Depends(bank_connection)]
AccountsDep = Annotated[AccountUseCases, Depends(accounts)]
SyncDep = Annotated[SyncUseCases, Depends(synchronization)]
CategorizationDep = Annotated[CategorizationUseCases, Depends(categorization)]
CategoriesDep = Annotated[CategoryUseCases, Depends(categories)]
RulesDep = Annotated[RuleUseCases, Depends(rules)]
TransactionsDep = Annotated[TransactionUseCases, Depends(transactions)]
DashboardDep = Annotated[DashboardUseCases, Depends(dashboard)]
BudgetsDep = Annotated[BudgetUseCases, Depends(budgets)]
GoalsDep = Annotated[GoalUseCases, Depends(goals)]
AISettingsDep = Annotated[AISettingsUseCases, Depends(ai_settings)]
