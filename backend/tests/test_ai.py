"""LLM providers and the LLM-backed transaction classifier."""

import json
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from bank_poc.application.ports.classifier import (
    CategoryOption,
    ClassificationExample,
    ClassificationItem,
    Suggestion,
)
from bank_poc.composition import create_classifier
from bank_poc.config import Settings
from bank_poc.domain.categories import CategoryKind
from bank_poc.infrastructure.ai.classifier import (
    SYSTEM_PROMPT,
    LLMTransactionClassifier,
    answer_schema,
    build_prompt,
)
from bank_poc.infrastructure.ai.providers import (
    LlamaCppProvider,
    LLMError,
    OpenAICompatibleProvider,
    OpenRouterProvider,
    create_llm_provider,
)

Handler = Callable[[httpx2.Request], httpx2.Response]

ITEMS = [
    ClassificationItem(1, "COMPRA TARJ. MERCADONA", Decimal("-23.10"), "EUR", None),
    ClassificationItem(2, "NÓMINA", Decimal("2000"), "EUR", date(2026, 12, 1)),
]
CATEGORIES = [
    CategoryOption(10, "Alimentación > Supermercado", CategoryKind.EXPENSE),
    CategoryOption(20, "Ingresos > Nómina", CategoryKind.INCOME),
]


def completion(content: Any) -> httpx2.Response:
    if not isinstance(content, str):
        content = json.dumps(content)
    return httpx2.Response(200, json={"choices": [{"message": {"content": content}}]})


class FakeLLM:
    """Replies with the queued responses and records the requests."""

    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


@pytest.fixture
def sleeps() -> list[float]:
    return []


def provider_for(
    llm: FakeLLM,
    sleeps: list[float],
    cls: type[OpenAICompatibleProvider],
    **kwargs: Any,
) -> OpenAICompatibleProvider:
    kwargs.setdefault("model", "test-model")
    if cls is not OpenRouterProvider:
        kwargs.setdefault("base_url", "http://llm.test/v1")
    return cls(
        transport=httpx2.MockTransport(llm.handle),
        sleep=sleeps.append,
        **kwargs,
    )


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def provider(llm: FakeLLM, sleeps: list[float]) -> Iterator[OpenAICompatibleProvider]:
    provider = provider_for(llm, sleeps, LlamaCppProvider)
    yield provider
    provider.close()


def complete(provider: OpenAICompatibleProvider) -> Any:
    return provider.complete_json(
        system="sys", user="usr", schema={"type": "object"}, schema_name="answer"
    )


def test_request_uses_chat_completions_with_json_schema(
    llm: FakeLLM, provider: OpenAICompatibleProvider
) -> None:
    llm.responses.append(completion({"ok": True}))

    assert complete(provider) == {"ok": True}

    [request] = llm.requests
    assert request.method == "POST"
    assert str(request.url) == "http://llm.test/v1/chat/completions"
    assert "authorization" not in request.headers
    assert llm.body() == {
        "model": "test-model",
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "answer",
                "strict": True,
                "schema": {"type": "object"},
            },
        },
    }


def test_openrouter_sends_key_and_privacy_preferences(
    llm: FakeLLM, sleeps: list[float]
) -> None:
    llm.responses.append(completion({"ok": True}))
    provider = provider_for(llm, sleeps, OpenRouterProvider, api_key="sk-test")

    complete(provider)

    [request] = llm.requests
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test"
    assert request.headers["x-title"] == "bank_poc"
    assert llm.body()["provider"] == {
        "require_parameters": True,
        "data_collection": "deny",
    }
    assert provider.name == "openrouter"


def test_openrouter_requires_a_key() -> None:
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        OpenRouterProvider(api_key="", model="m")


@pytest.mark.parametrize(
    "content",
    ['```json\n{"ok": true}\n```', '```\n{"ok": true}```', '  {"ok": true}  '],
)
def test_answer_in_code_fences_is_parsed(
    llm: FakeLLM, provider: OpenAICompatibleProvider, content: str
) -> None:
    llm.responses.append(completion(content))

    assert complete(provider) == {"ok": True}


def test_retries_rate_limits_server_and_network_errors(
    llm: FakeLLM, sleeps: list[float]
) -> None:
    llm.responses += [
        httpx2.Response(429, headers={"Retry-After": "5"}),
        httpx2.ConnectError("down"),
        httpx2.Response(503),
        completion({"ok": True}),
    ]
    provider = provider_for(llm, sleeps, LlamaCppProvider, max_retries=3)

    assert complete(provider) == {"ok": True}
    assert len(llm.requests) == 4
    assert sleeps == [5.0, 2.0, 4.0]


def test_gives_up_after_the_retries(
    llm: FakeLLM, provider: OpenAICompatibleProvider, sleeps: list[float]
) -> None:
    llm.responses += [httpx2.Response(502)] * 3

    with pytest.raises(LLMError) as raised:
        complete(provider)

    assert raised.value.status_code == 502
    assert len(llm.requests) == 3
    assert sleeps == [1.0, 2.0]


def test_network_error_after_the_retries(
    llm: FakeLLM, provider: OpenAICompatibleProvider
) -> None:
    llm.responses += [httpx2.ConnectError("down")] * 3

    with pytest.raises(LLMError, match="llamacpp unreachable"):
        complete(provider)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (
            httpx2.Response(400, json={"error": {"message": "bad schema"}}),
            "[400] bad schema",
        ),
        (httpx2.Response(401, json={"error": "no key"}), "[401] no key"),
        (httpx2.Response(404, text="nope"), "[404] Not Found"),
        (
            httpx2.Response(400, json={"error": {"message": "x" * 500}}),
            "[400] " + "x" * 300,
        ),
    ],
)
def test_client_errors_are_not_retried(
    llm: FakeLLM,
    provider: OpenAICompatibleProvider,
    response: httpx2.Response,
    message: str,
) -> None:
    llm.responses.append(response)

    with pytest.raises(LLMError) as raised:
        complete(provider)

    assert str(raised.value) == message
    assert len(llm.requests) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx2.Response(200, text="<html>"), "did not return JSON"),
        (httpx2.Response(200, json={"choices": []}), "Unexpected response"),
        (completion("   "), "empty answer"),
        (completion("not json"), "not valid JSON"),
    ],
)
def test_bad_answers(
    llm: FakeLLM,
    provider: OpenAICompatibleProvider,
    response: httpx2.Response,
    message: str,
) -> None:
    llm.responses.append(response)

    with pytest.raises(LLMError, match=message):
        complete(provider)


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_create_llm_provider() -> None:
    assert create_llm_provider(settings(llm_provider="none")) is None

    local = create_llm_provider(
        settings(
            llm_provider="llamacpp",
            llamacpp_base_url="http://llamacpp:8080/v1",
            llamacpp_model="qwen",
        )
    )
    assert isinstance(local, LlamaCppProvider)
    assert local.model == "qwen"
    local.close()

    remote = create_llm_provider(
        settings(llm_provider="openrouter", openrouter_api_key="sk-test")
    )
    assert isinstance(remote, OpenRouterProvider)
    assert remote.model == "openai/gpt-4o-mini"
    remote.close()

    with pytest.raises(LLMError):
        create_llm_provider(settings(llm_provider="openrouter"))


def test_create_classifier_is_disabled_when_misconfigured() -> None:
    assert create_classifier(settings(llm_provider="none")) is None
    assert create_classifier(settings(llm_provider="openrouter")) is None

    classifier = create_classifier(settings(llm_provider="llamacpp"))
    assert classifier is not None
    assert classifier.provider_name == "llamacpp"
    classifier.close()


def test_settings_redact_terms_and_bounds() -> None:
    assert settings(ai_redact_terms=" Ana María , ,Pérez").redact_terms == [
        "Ana María",
        "Pérez",
    ]
    assert settings().redact_terms == []
    with pytest.raises(ValueError):
        settings(ai_confidence_threshold="1.5")
    with pytest.raises(ValueError):
        settings(ai_batch_size=0)


# --- Classifier -------------------------------------------------------------


class StubProvider:
    name = "stub"

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def complete_json(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.answer

    def close(self) -> None:
        self.closed = True


def test_classifier_sends_prompt_and_schema() -> None:
    provider = StubProvider(
        {
            "results": [
                {"id": 1, "category_id": 10, "confidence": 0.97, "why": "shop"},
                {"id": 2, "category_id": 20, "confidence": 1.2},
            ]
        }
    )
    classifier = LLMTransactionClassifier(provider)
    examples = [ClassificationExample("CAFÉ BAR", Decimal("-2.5"), 10)]

    suggestions = classifier.classify(ITEMS, categories=CATEGORIES, examples=examples)

    assert suggestions == [
        Suggestion(1, 10, Decimal("0.970")),
        Suggestion(2, 20, Decimal("1.000")),
    ]
    [call] = provider.calls
    assert call["system"] == SYSTEM_PROMPT
    assert call["user"] == build_prompt(ITEMS, CATEGORIES, examples)
    assert call["schema"] == answer_schema(ITEMS, CATEGORIES)
    assert call["schema_name"] == "transaction_categories"
    classifier.close()
    assert provider.closed


def test_classifier_skips_empty_requests() -> None:
    provider = StubProvider({"results": []})
    classifier = LLMTransactionClassifier(provider)

    assert classifier.classify([], categories=CATEGORIES) == []
    assert classifier.classify(ITEMS, categories=[]) == []
    assert provider.calls == []


@pytest.mark.parametrize(
    "answer",
    [
        {"results": [{"id": 1, "category_id": 10}]},
        {"results": [{"id": "x", "category_id": 10, "confidence": 0.5}]},
        {"results": [{"id": 1, "category_id": 10, "confidence": "NaN"}]},
        {"other": []},
        ["not", "an", "object"],
    ],
)
def test_classifier_rejects_answers_off_schema(answer: Any) -> None:
    classifier = LLMTransactionClassifier(StubProvider(answer))

    with pytest.raises(LLMError, match="does not match the schema"):
        classifier.classify(ITEMS, categories=CATEGORIES)


def test_build_prompt() -> None:
    examples = [ClassificationExample("CAFÉ BAR", Decimal("-2.50"), 10)]

    prompt = build_prompt(ITEMS, CATEGORIES, examples)

    assert prompt.splitlines() == [
        "Categories (id: name [kind]):",
        "10: Alimentación > Supermercado [expense]",
        "20: Ingresos > Nómina [income]",
        "",
        "Transactions already categorized by the user:",
        '{"description": "CAFÉ BAR", "amount": "-2.50", "category_id": 10}',
        "",
        "Transactions to categorize:",
        '{"id": 1, "description": "COMPRA TARJ. MERCADONA", "amount": "-23.10", '
        '"currency": "EUR", "date": null}',
        '{"id": 2, "description": "NÓMINA", "amount": "2000", "currency": "EUR", '
        '"date": "2026-12-01"}',
    ]
    assert "already categorized" not in build_prompt(ITEMS, CATEGORIES, [])


def test_answer_schema_restricts_ids() -> None:
    schema = answer_schema(ITEMS, CATEGORIES)

    result = schema["properties"]["results"]["items"]
    assert result["properties"]["id"]["enum"] == [1, 2]
    assert result["properties"]["category_id"]["enum"] == [10, 20]
    assert result["additionalProperties"] is False
    assert schema["required"] == ["results"]
