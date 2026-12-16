from bank_poc.application.ports.bank_gateway import BankGateway, BankInfo


class ListBanks:
    def __init__(self, gateway: BankGateway) -> None:
        self._gateway = gateway

    def execute(self, country: str) -> list[BankInfo]:
        return self._gateway.list_banks(country)
