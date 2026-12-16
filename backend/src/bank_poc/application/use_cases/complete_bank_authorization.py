from bank_poc.application.clock import Clock, utc_now
from bank_poc.application.ports.bank_gateway import BankGateway
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.application.services import save_authorized_session
from bank_poc.domain.errors import AuthorizationError


class CompleteBankAuthorization:
    """Handle the bank callback: validate `state` and store the new consent."""

    def __init__(
        self, uow: UnitOfWork, gateway: BankGateway, *, clock: Clock = utc_now
    ) -> None:
        self._uow = uow
        self._gateway = gateway
        self._clock = clock

    def execute(self, *, state: str, code: str) -> None:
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
