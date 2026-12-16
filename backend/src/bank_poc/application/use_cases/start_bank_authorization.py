from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.errors import BankNotFoundError
from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import (
    AUTH_REQUEST_TTL,
    BankAuthRequest,
    consent_valid_until,
)


class StartBankAuthorization:
    """Start the consent flow; returns the bank URL the user must visit."""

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

    def execute(self, *, aspsp_name: str, aspsp_country: str) -> str:
        now = self._clock()
        bank = next(
            (
                b
                for b in self._gateway.list_banks(aspsp_country)
                if b.name == aspsp_name
            ),
            None,
        )
        if bank is None:
            raise BankNotFoundError(f"Bank not found: {aspsp_name} ({aspsp_country})")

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
