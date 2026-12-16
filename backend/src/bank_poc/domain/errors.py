"""Business rule violations raised by the domain entities."""


class DomainError(Exception):
    pass


class ConsentRequiredError(DomainError):
    """The bank consent is missing, expired or revoked: re-authorize."""


class InvalidValueError(DomainError):
    """An entity cannot be created or changed with the given values."""


class InvalidRuleError(InvalidValueError):
    """A categorization rule cannot be created as given."""


class InvalidCategoryError(InvalidValueError):
    pass


class InvalidBudgetError(InvalidValueError):
    pass


class InvalidGoalError(InvalidValueError):
    pass


class InvalidSettingsError(InvalidValueError):
    pass


class AuthorizationError(DomainError):
    """A bank authorization callback cannot be accepted."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
