"""Connect to a bank: choose it and go through its consent flow."""

from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.errors import BankNotFoundError
from bank_poc.application.ports.bank_gateway import BankGateway, BankInfo
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import save_authorized_session
from bank_poc.domain.banking import (
    AUTH_REQUEST_TTL,
    BankAuthRequest,
    consent_valid_until,
)
from bank_poc.domain.errors import AuthorizationError


class BankConnectionUseCases:
    def __init__(
        self,
        uow: UnitOfWork,
        gateway: BankGateway,
        *,
        redirect_url: str,
        clock: Clock = utc_now,
    ) -> None:
        self._uow = uow
        self._gateway = gateway
        self._redirect_url = redirect_url
        self._clock = clock

    def list_banks(self, country: str) -> list[BankInfo]:
        return self._gateway.list_banks(country)

    def start_authorization(self, *, aspsp_name: str, aspsp_country: str) -> str:
        """Start the consent flow; returns the bank URL the user must visit."""
        now = self._clock()
        bank = self._find_bank(aspsp_name, aspsp_country)
        request = BankAuthRequest.new(
            aspsp_name=bank.name, aspsp_country=bank.country, now=now
        )
        url = self._gateway.start_authorization(
            aspsp_name=bank.name,
            aspsp_country=bank.country,
            valid_until=consent_valid_until(now, bank.maximum_consent_validity),
            state=request.state,
            redirect_url=self._redirect_url,
        )
        with self._uow as uow:
            # Forget stale requests so the table does not grow forever
            uow.auth_requests.delete_created_before(now - AUTH_REQUEST_TTL)
            uow.auth_requests.add(request)
            uow.commit()
        return url

    def complete_authorization(self, *, state: str, code: str) -> None:
        """Handle the bank callback: validate `state` and store the new consent."""
        now = self._clock()
        with self._uow as uow:
            request = uow.auth_requests.get_by_state(state)
            if request is None:
                raise AuthorizationError(
                    "invalid_state", "Unknown or already used state"
                )
            request.consume(now)
            # Committed before calling the bank so the state cannot be replayed
            uow.commit()

            session = self._gateway.create_session(code)
            save_authorized_session(uow, session, now)
            uow.commit()

    def _find_bank(self, aspsp_name: str, aspsp_country: str) -> BankInfo:
        for bank in self._gateway.list_banks(aspsp_country):
            if bank.name == aspsp_name:
                return bank
        raise BankNotFoundError(f"Bank not found: {aspsp_name} ({aspsp_country})")
