"""AI settings chosen in the app; they override the environment (`.env`)."""

from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from bank_poc.api.deps import (
    ClassifierCacheDep,
    ClassifierDep,
    EffectiveSettingsDep,
    GetAISettingsDep,
    SettingsDep,
    UpdateAISettingsDep,
)
from bank_poc.application.use_cases.ai_settings import AISettingsInput
from bank_poc.composition import apply_ai_settings
from bank_poc.config import Settings
from bank_poc.domain.settings import MODEL_NAME_MAX_LENGTH, AIProvider, AISettings

router = APIRouter(prefix="/api/settings", tags=["settings"])


class AISettingsOverrides(BaseModel):
    """null keeps the value from the environment."""

    llm_provider: AIProvider | None = None
    openrouter_model: str | None = Field(None, max_length=MODEL_NAME_MAX_LENGTH)
    llamacpp_model: str | None = Field(None, max_length=MODEL_NAME_MAX_LENGTH)
    # AI suggestions below it go to the review queue
    confidence_threshold: Decimal | None = Field(None, ge=0, le=1)


class EffectiveAISettings(BaseModel):
    llm_provider: AIProvider
    openrouter_model: str
    llamacpp_model: str
    confidence_threshold: Decimal


class AISettingsOut(BaseModel):
    # The values in use: the overrides, else the environment
    effective: EffectiveAISettings
    overrides: AISettingsOverrides
    # False when the provider is "none" or misconfigured (e.g. no API key)
    ai_enabled: bool


def _out(settings: Settings, overrides: AISettings, ai_enabled: bool) -> AISettingsOut:
    return AISettingsOut(
        effective=EffectiveAISettings(
            llm_provider=settings.llm_provider,
            openrouter_model=settings.openrouter_model,
            llamacpp_model=settings.llamacpp_model,
            confidence_threshold=settings.ai_confidence_threshold,
        ),
        overrides=AISettingsOverrides(
            llm_provider=overrides.llm_provider,
            openrouter_model=overrides.openrouter_model,
            llamacpp_model=overrides.llamacpp_model,
            confidence_threshold=overrides.confidence_threshold,
        ),
        ai_enabled=ai_enabled,
    )


@router.get("/ai")
def get_ai_settings(
    get: GetAISettingsDep,
    effective: EffectiveSettingsDep,
    classifier: ClassifierDep,
) -> AISettingsOut:
    return _out(effective, get.execute(), classifier is not None)


@router.put("/ai")
def update_ai_settings(
    body: AISettingsOverrides,
    update: UpdateAISettingsDep,
    settings: SettingsDep,
    classifiers: ClassifierCacheDep,
) -> AISettingsOut:
    """Replace the overrides; the next sync and categorization use them."""
    saved = update.execute(
        AISettingsInput(
            llm_provider=body.llm_provider,
            openrouter_model=body.openrouter_model,
            llamacpp_model=body.llamacpp_model,
            confidence_threshold=body.confidence_threshold,
        )
    )
    effective = apply_ai_settings(settings, saved)
    return _out(effective, saved, classifiers.get(effective) is not None)
