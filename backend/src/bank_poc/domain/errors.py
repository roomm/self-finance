"""Business rule violations raised by the domain entities."""


class DomainError(Exception):
    pass


class ConsentRequiredError(DomainError):
    """The bank consent is missing, expired or revoked: re-authorize."""


class InvalidRuleError(DomainError):
    """A categorization rule cannot be created as given."""


class AuthorizationError(DomainError):
    """A bank authorization callback cannot be accepted."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
