"""Errors raised by the use cases (besides the domain errors)."""


class ApplicationError(Exception):
    pass


class SyncAlreadyRunningError(ApplicationError):
    pass


class BankNotFoundError(ApplicationError):
    pass


class AccountNotFoundError(ApplicationError):
    pass
