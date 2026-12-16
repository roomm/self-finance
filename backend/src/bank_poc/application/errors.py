"""Errors raised by the use cases (besides the domain errors).

The API maps `NotFoundError` to 404, `ConflictError` to 409 and
`InvalidInputError` (and the domain `InvalidValueError`) to 422.
"""


class ApplicationError(Exception):
    pass


class NotFoundError(ApplicationError):
    """The entity the request is about does not exist."""


class ConflictError(ApplicationError):
    """The request conflicts with the stored data."""


class InvalidInputError(ApplicationError):
    """Invalid request values, such as a reference to a missing entity."""


class SyncAlreadyRunningError(ConflictError):
    pass


class BankNotFoundError(NotFoundError):
    pass


class AccountNotFoundError(NotFoundError):
    pass


class TransactionNotFoundError(NotFoundError):
    pass


class CategoryNotFoundError(NotFoundError):
    pass


class RuleNotFoundError(NotFoundError):
    pass


class BudgetNotFoundError(NotFoundError):
    pass


class GoalNotFoundError(NotFoundError):
    pass


class NotCategorizedError(ConflictError):
    """The transaction has no category to confirm."""


class DuplicateError(ConflictError):
    pass


class CategoryInUseError(ConflictError):
    """The category has subcategories, transactions or budgets."""
