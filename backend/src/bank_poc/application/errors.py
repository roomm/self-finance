"""Errors raised by the use cases (besides the domain errors)."""


class ApplicationError(Exception):
    pass


class SyncAlreadyRunningError(ApplicationError):
    pass


class BankNotFoundError(ApplicationError):
    pass


class AccountNotFoundError(ApplicationError):
    pass


class TransactionNotFoundError(ApplicationError):
    pass


class CategoryNotFoundError(ApplicationError):
    pass


class NotCategorizedError(ApplicationError):
    """The transaction has no category to confirm."""
