from dataclasses import dataclass

from bank_poc.application.errors import AccountNotFoundError
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import Account, mask_iban


@dataclass(frozen=True)
class AccountView:
    id: int
    name: str | None
    # Masked: never expose full account numbers
    iban: str | None
    currency: str
    ignored: bool

    @classmethod
    def of(cls, account: Account) -> AccountView:
        return cls(
            id=account.id,
            name=account.name,
            iban=mask_iban(account.iban),
            currency=account.currency,
            ignored=account.ignored,
        )


@dataclass(frozen=True)
class AccountInput:
    # Left out of the dashboard and the budgets (still synced and listed)
    ignored: bool


class UpdateAccount:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, account_id: int, data: AccountInput) -> AccountView:
        with self._uow as uow:
            account = uow.accounts.get(account_id)
            if account is None:
                raise AccountNotFoundError(f"Account {account_id} not found")
            account.ignored = data.ignored
            uow.commit()
            return AccountView.of(account)
