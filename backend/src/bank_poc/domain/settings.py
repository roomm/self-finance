"""AI settings chosen in the app; they override the environment configuration."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from bank_poc.domain.categories import to_confidence
from bank_poc.domain.errors import InvalidSettingsError

MODEL_NAME_MAX_LENGTH = 200


class AIProvider(StrEnum):
    # Rules and manual review only
    NONE = "none"
    OPENROUTER = "openrouter"
    LLAMACPP = "llamacpp"


@dataclass(eq=False)
class AISettings:
    """None keeps the value from the environment (`.env`)."""

    llm_provider: AIProvider | None = None
    openrouter_model: str | None = None
    llamacpp_model: str | None = None
    confidence_threshold: Decimal | None = None

    def update(
        self,
        *,
        llm_provider: AIProvider | None,
        openrouter_model: str | None,
        llamacpp_model: str | None,
        confidence_threshold: Decimal | None,
    ) -> None:
        if confidence_threshold is not None:
            if not 0 <= confidence_threshold <= 1:
                raise InvalidSettingsError(
                    "The confidence threshold must be between 0 and 1"
                )
            confidence_threshold = to_confidence(confidence_threshold)
        openrouter_model = _model_name(openrouter_model)
        llamacpp_model = _model_name(llamacpp_model)
        self.llm_provider = llm_provider
        self.openrouter_model = openrouter_model
        self.llamacpp_model = llamacpp_model
        self.confidence_threshold = confidence_threshold


def _model_name(name: str | None) -> str | None:
    if name is None or not name.strip():
        return None
    name = name.strip()
    if len(name) > MODEL_NAME_MAX_LENGTH:
        raise InvalidSettingsError(
            f"The model name is longer than {MODEL_NAME_MAX_LENGTH} characters"
        )
    return name
