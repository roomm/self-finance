"""Dependency wiring: builds the use cases with their adapters per request."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status

from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.use_cases.complete_bank_authorization import (
    CompleteBankAuthorization,
)
from bank_poc.application.use_cases.get_bank_status import GetBankStatus
from bank_poc.application.use_cases.list_banks import ListBanks
from bank_poc.application.use_cases.list_sync_runs import ListSyncRuns
from bank_poc.application.use_cases.start_bank_authorization import (
    StartBankAuthorization,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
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
    uow: UowDep, gateway: GatewayDep, settings: SettingsDep
) -> SyncAccounts:
    return SyncAccounts(uow, gateway, overlap_days=settings.sync_overlap_days)


def get_bank_status(uow: UowDep, settings: SettingsDep) -> GetBankStatus:
    return GetBankStatus(uow, consent_warning_days=settings.consent_warning_days)


def list_sync_runs(uow: UowDep) -> ListSyncRuns:
    return ListSyncRuns(uow)


ListBanksDep = Annotated[ListBanks, Depends(list_banks)]
StartBankAuthorizationDep = Annotated[
    StartBankAuthorization, Depends(start_bank_authorization)
]
CompleteBankAuthorizationDep = Annotated[
    CompleteBankAuthorization, Depends(complete_bank_authorization)
]
SyncAccountsDep = Annotated[SyncAccounts, Depends(sync_accounts)]
GetBankStatusDep = Annotated[GetBankStatus, Depends(get_bank_status)]
ListSyncRunsDep = Annotated[ListSyncRuns, Depends(list_sync_runs)]
