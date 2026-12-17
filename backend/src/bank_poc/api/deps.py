"""Dependency wiring: builds the use cases with their adapters per request."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status

from bank_poc.application.clock import Today
from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.classifier import TransactionClassifier
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.use_cases.ai_settings import (
    GetAISettings,
    UpdateAISettings,
)
from bank_poc.application.use_cases.budgets import (
    CreateBudget,
    DeleteBudget,
    GetBudget,
    GetBudgetStatus,
    ListBudgets,
    UpdateBudget,
)
from bank_poc.application.use_cases.complete_bank_authorization import (
    CompleteBankAuthorization,
)
from bank_poc.application.use_cases.dashboard import (
    GetCategoryTotals,
    GetCategoryTrends,
    GetMonthlyBalances,
    GetMonthlySummary,
)
from bank_poc.application.use_cases.get_bank_status import GetBankStatus
from bank_poc.application.use_cases.goals import (
    ContributeToGoal,
    CreateGoal,
    DeleteGoal,
    GetGoal,
    ListGoals,
    UpdateGoal,
)
from bank_poc.application.use_cases.list_banks import ListBanks
from bank_poc.application.use_cases.list_sync_runs import ListSyncRuns
from bank_poc.application.use_cases.manage_accounts import UpdateAccount
from bank_poc.application.use_cases.manage_categories import (
    CreateCategory,
    DeleteCategory,
    GetCategory,
    UpdateCategory,
)
from bank_poc.application.use_cases.manage_rules import (
    CreateRule,
    DeleteRule,
    GetRule,
    ListRules,
    PreviewRule,
    UpdateRule,
)
from bank_poc.application.use_cases.review_categories import (
    ConfirmCategory,
    CorrectCategory,
    ListCategories,
    ListReviewQueue,
)
from bank_poc.application.use_cases.start_bank_authorization import (
    StartBankAuthorization,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.application.use_cases.transactions import (
    ExportTransactions,
    ListTransactions,
)
from bank_poc.composition import (
    ClassifierCache,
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


def list_banks(gateway: GatewayDep) -> ListBanks:
    return ListBanks(gateway)


def start_bank_authorization(
    uow: UowDep, gateway: GatewayDep, settings: SettingsDep
) -> StartBankAuthorization:
    return StartBankAuthorization(
        uow, gateway, redirect_url=settings.enable_banking_redirect_url
    )


def complete_bank_authorization(
    uow: UowDep, gateway: GatewayDep
) -> CompleteBankAuthorization:
    return CompleteBankAuthorization(uow, gateway)


def sync_accounts(
    uow: UowDep,
    gateway: GatewayDep,
    settings: EffectiveSettingsDep,
    classifier: ClassifierDep,
) -> SyncAccounts:
    return build_sync(uow, gateway, settings, classifier)


def get_bank_status(uow: UowDep, settings: SettingsDep) -> GetBankStatus:
    return GetBankStatus(uow, consent_warning_days=settings.consent_warning_days)


def update_account(uow: UowDep) -> UpdateAccount:
    return UpdateAccount(uow)


def list_sync_runs(uow: UowDep) -> ListSyncRuns:
    return ListSyncRuns(uow)


def list_categories(uow: UowDep) -> ListCategories:
    return ListCategories(uow)


def list_review_queue(uow: UowDep, settings: EffectiveSettingsDep) -> ListReviewQueue:
    return ListReviewQueue(uow, confidence_threshold=settings.ai_confidence_threshold)


def confirm_category(uow: UowDep) -> ConfirmCategory:
    return ConfirmCategory(uow)


def correct_category(uow: UowDep) -> CorrectCategory:
    return CorrectCategory(uow)


def list_transactions(uow: UowDep) -> ListTransactions:
    return ListTransactions(uow)


def export_transactions(uow: UowDep) -> ExportTransactions:
    return ExportTransactions(uow)


def get_category(uow: UowDep) -> GetCategory:
    return GetCategory(uow)


def create_category(uow: UowDep) -> CreateCategory:
    return CreateCategory(uow)


def update_category(uow: UowDep) -> UpdateCategory:
    return UpdateCategory(uow)


def delete_category(uow: UowDep) -> DeleteCategory:
    return DeleteCategory(uow)


def list_rules(uow: UowDep) -> ListRules:
    return ListRules(uow)


def get_rule(uow: UowDep) -> GetRule:
    return GetRule(uow)


def create_rule(uow: UowDep) -> CreateRule:
    return CreateRule(uow)


def update_rule(uow: UowDep) -> UpdateRule:
    return UpdateRule(uow)


def delete_rule(uow: UowDep) -> DeleteRule:
    return DeleteRule(uow)


def preview_rule(uow: UowDep) -> PreviewRule:
    return PreviewRule(uow)


def get_monthly_summary(uow: UowDep, today: TodayDep) -> GetMonthlySummary:
    return GetMonthlySummary(uow, today=today)


def get_monthly_balances(uow: UowDep, today: TodayDep) -> GetMonthlyBalances:
    return GetMonthlyBalances(uow, today=today)


def get_category_totals(uow: UowDep, today: TodayDep) -> GetCategoryTotals:
    return GetCategoryTotals(uow, today=today)


def get_category_trends(uow: UowDep, today: TodayDep) -> GetCategoryTrends:
    return GetCategoryTrends(uow, today=today)


def list_budgets(uow: UowDep) -> ListBudgets:
    return ListBudgets(uow)


def get_budget(uow: UowDep) -> GetBudget:
    return GetBudget(uow)


def create_budget(uow: UowDep) -> CreateBudget:
    return CreateBudget(uow)


def update_budget(uow: UowDep) -> UpdateBudget:
    return UpdateBudget(uow)


def delete_budget(uow: UowDep) -> DeleteBudget:
    return DeleteBudget(uow)


def get_budget_status(uow: UowDep, today: TodayDep) -> GetBudgetStatus:
    return GetBudgetStatus(uow, today=today)


def list_goals(uow: UowDep, today: TodayDep) -> ListGoals:
    return ListGoals(uow, today=today)


def get_goal(uow: UowDep, today: TodayDep) -> GetGoal:
    return GetGoal(uow, today=today)


def create_goal(uow: UowDep, today: TodayDep) -> CreateGoal:
    return CreateGoal(uow, today=today)


def update_goal(uow: UowDep, today: TodayDep) -> UpdateGoal:
    return UpdateGoal(uow, today=today)


def contribute_to_goal(uow: UowDep, today: TodayDep) -> ContributeToGoal:
    return ContributeToGoal(uow, today=today)


def delete_goal(uow: UowDep) -> DeleteGoal:
    return DeleteGoal(uow)


def get_ai_settings(uow: UowDep) -> GetAISettings:
    return GetAISettings(uow)


def update_ai_settings(uow: UowDep) -> UpdateAISettings:
    return UpdateAISettings(uow)


ListBanksDep = Annotated[ListBanks, Depends(list_banks)]
StartBankAuthorizationDep = Annotated[
    StartBankAuthorization, Depends(start_bank_authorization)
]
CompleteBankAuthorizationDep = Annotated[
    CompleteBankAuthorization, Depends(complete_bank_authorization)
]
SyncAccountsDep = Annotated[SyncAccounts, Depends(sync_accounts)]
GetBankStatusDep = Annotated[GetBankStatus, Depends(get_bank_status)]
UpdateAccountDep = Annotated[UpdateAccount, Depends(update_account)]
ListSyncRunsDep = Annotated[ListSyncRuns, Depends(list_sync_runs)]
ListCategoriesDep = Annotated[ListCategories, Depends(list_categories)]
ListReviewQueueDep = Annotated[ListReviewQueue, Depends(list_review_queue)]
ConfirmCategoryDep = Annotated[ConfirmCategory, Depends(confirm_category)]
CorrectCategoryDep = Annotated[CorrectCategory, Depends(correct_category)]
ListTransactionsDep = Annotated[ListTransactions, Depends(list_transactions)]
ExportTransactionsDep = Annotated[ExportTransactions, Depends(export_transactions)]
GetCategoryDep = Annotated[GetCategory, Depends(get_category)]
CreateCategoryDep = Annotated[CreateCategory, Depends(create_category)]
UpdateCategoryDep = Annotated[UpdateCategory, Depends(update_category)]
DeleteCategoryDep = Annotated[DeleteCategory, Depends(delete_category)]
ListRulesDep = Annotated[ListRules, Depends(list_rules)]
GetRuleDep = Annotated[GetRule, Depends(get_rule)]
CreateRuleDep = Annotated[CreateRule, Depends(create_rule)]
UpdateRuleDep = Annotated[UpdateRule, Depends(update_rule)]
DeleteRuleDep = Annotated[DeleteRule, Depends(delete_rule)]
PreviewRuleDep = Annotated[PreviewRule, Depends(preview_rule)]
GetMonthlySummaryDep = Annotated[GetMonthlySummary, Depends(get_monthly_summary)]
GetMonthlyBalancesDep = Annotated[GetMonthlyBalances, Depends(get_monthly_balances)]
GetCategoryTotalsDep = Annotated[GetCategoryTotals, Depends(get_category_totals)]
GetCategoryTrendsDep = Annotated[GetCategoryTrends, Depends(get_category_trends)]
ListBudgetsDep = Annotated[ListBudgets, Depends(list_budgets)]
GetBudgetDep = Annotated[GetBudget, Depends(get_budget)]
CreateBudgetDep = Annotated[CreateBudget, Depends(create_budget)]
UpdateBudgetDep = Annotated[UpdateBudget, Depends(update_budget)]
DeleteBudgetDep = Annotated[DeleteBudget, Depends(delete_budget)]
GetBudgetStatusDep = Annotated[GetBudgetStatus, Depends(get_budget_status)]
ListGoalsDep = Annotated[ListGoals, Depends(list_goals)]
GetGoalDep = Annotated[GetGoal, Depends(get_goal)]
CreateGoalDep = Annotated[CreateGoal, Depends(create_goal)]
UpdateGoalDep = Annotated[UpdateGoal, Depends(update_goal)]
ContributeToGoalDep = Annotated[ContributeToGoal, Depends(contribute_to_goal)]
DeleteGoalDep = Annotated[DeleteGoal, Depends(delete_goal)]
GetAISettingsDep = Annotated[GetAISettings, Depends(get_ai_settings)]
UpdateAISettingsDep = Annotated[UpdateAISettings, Depends(update_ai_settings)]
