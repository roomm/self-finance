"""Effective AI settings and the classifier cache."""

from decimal import Decimal

import pytest

from bank_poc import composition
from bank_poc.composition import (
    ClassifierCache,
    apply_ai_settings,
    load_effective_settings,
)
from bank_poc.config import Settings
from bank_poc.domain.settings import AIProvider, AISettings
from tests.fakes import InMemoryUnitOfWork


def env_settings() -> Settings:
    return Settings(
        llm_provider=AIProvider.NONE,
        openrouter_model="env/model",
        llamacpp_model="env-local",
        ai_confidence_threshold=Decimal("0.8"),
    )


def test_without_overrides_the_environment_settings_are_kept() -> None:
    settings = env_settings()

    assert apply_ai_settings(settings, AISettings()) is settings


def test_overrides_replace_only_their_values() -> None:
    settings = env_settings()
    overrides = AISettings(
        llm_provider=AIProvider.OPENROUTER, confidence_threshold=Decimal("0.6")
    )

    effective = apply_ai_settings(settings, overrides)

    assert effective.llm_provider == "openrouter"
    assert effective.ai_confidence_threshold == Decimal("0.6")
    assert (effective.openrouter_model, effective.llamacpp_model) == (
        "env/model",
        "env-local",
    )
    assert settings.llm_provider == "none"


def test_load_effective_settings_reads_the_saved_overrides() -> None:
    uow = InMemoryUnitOfWork()
    settings = env_settings()

    before = load_effective_settings(uow, settings)
    uow.ai_settings.add(AISettings(llamacpp_model="saved-local"))
    uow.store.commit()
    after = load_effective_settings(uow, settings)

    assert before is settings
    assert after.llamacpp_model == "saved-local"


def test_classifier_cache_reuses_the_classifier_until_the_settings_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[Settings] = []

    def create(settings: Settings) -> object:
        created.append(settings)
        return object()

    monkeypatch.setattr(composition, "create_classifier", create)
    cache = ClassifierCache()
    settings = env_settings()
    # The threshold does not change the classifier
    threshold = settings.model_copy(update={"ai_confidence_threshold": Decimal(1)})
    model = settings.model_copy(update={"openrouter_model": "other/model"})

    first = cache.get(settings)
    same = cache.get(threshold)
    changed = cache.get(model)

    assert first is same
    assert changed is not first
    assert created == [settings, model]
