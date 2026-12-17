"""Bank connection endpoints: consent flow, connection status and accounts."""

import logging
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from bank_poc.api.deps import (
    CompleteBankAuthorizationDep,
    GetBankStatusDep,
    ListBanksDep,
    SettingsDep,
    StartBankAuthorizationDep,
    SyncAccountsDep,
    UpdateAccountDep,
)
from bank_poc.application.errors import BankNotFoundError
from bank_poc.application.ports.bank_gateway import BankGatewayError
from bank_poc.application.use_cases.manage_accounts import AccountInput
from bank_poc.domain.banking import BankSessionStatus, SyncStatus
from bank_poc.domain.errors import AuthorizationError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/bank", tags=["bank"])


class AspspOut(BaseModel):
    name: str
    country: str
    maximum_consent_validity: int | None


class AuthRequest(BaseModel):
    aspsp_name: str
    aspsp_country: str = "ES"


class AuthResponse(BaseModel):
    url: str


class AccountStatus(BaseModel):
    id: int
    name: str | None
    iban: str | None
    currency: str
    # Left out of the dashboard and the budgets
    ignored: bool
    transaction_count: int
    last_sync_at: datetime | None
    last_sync_status: SyncStatus | None
    last_sync_error: str | None


class AccountUpdate(BaseModel):
    ignored: bool


class AccountOut(BaseModel):
    id: int
    name: str | None
    iban: str | None
    currency: str
    ignored: bool


class BankStatus(BaseModel):
    connected: bool
    aspsp_name: str | None
    status: BankSessionStatus | None
    valid_until: datetime | None
    days_left: int | None
    expires_soon: bool
    reauthorization_required: bool
    accounts: list[AccountStatus]


@router.get("/aspsps")
def list_aspsps(list_banks: ListBanksDep, country: str = "ES") -> list[AspspOut]:
    try:
        banks = list_banks.execute(country)
    except BankGatewayError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return [AspspOut.model_validate(bank, from_attributes=True) for bank in banks]


@router.post("/auth")
def start_auth(
    body: AuthRequest, start_authorization: StartBankAuthorizationDep
) -> AuthResponse:
    try:
        url = start_authorization.execute(
            aspsp_name=body.aspsp_name, aspsp_country=body.aspsp_country
        )
    except BankNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except BankGatewayError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return AuthResponse(url=url)


@router.get("/callback", status_code=status.HTTP_303_SEE_OTHER)
def auth_callback(
    complete_authorization: CompleteBankAuthorizationDep,
    sync_accounts: SyncAccountsDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    def redirect(**params: str) -> RedirectResponse:
        url = f"{settings.frontend_url.rstrip('/')}/?{urlencode(params)}"
        return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)

    if error or not code or not state:
        return redirect(bank="error", reason=error or "missing_code")
    try:
        complete_authorization.execute(state=state, code=code)
    except AuthorizationError as exc:
        return redirect(bank="error", reason=exc.reason)
    except BankGatewayError as exc:
        logger.warning("Bank session creation failed: %s", exc)
        return redirect(bank="error", reason="bank_error")

    background.add_task(sync_accounts.run_in_background)
    return redirect(bank="connected")


@router.get("/status")
def bank_status(get_status: GetBankStatusDep) -> BankStatus:
    return BankStatus.model_validate(get_status.execute(), from_attributes=True)


@router.put("/accounts/{account_id}")
def update_account(
    account_id: int, body: AccountUpdate, update: UpdateAccountDep
) -> AccountOut:
    """Ignored accounts are still synced and listed in the transactions, but
    left out of the dashboard and the budgets."""
    account = update.execute(account_id, AccountInput(ignored=body.ignored))
    return AccountOut.model_validate(account, from_attributes=True)
