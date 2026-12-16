"""LLM providers: chat completions with a JSON schema for the answer."""

import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx2

from bank_poc.application.ports.classifier import ClassifierError
from bank_poc.config import Settings

logger = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
ERROR_MESSAGE_MAX_LENGTH = 300
# Some local models wrap the JSON in a Markdown code block
_CODE_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMError(ClassifierError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    def __str__(self) -> str:
        message = str(self.args[0])
        if self.status_code is None:
            return message
        return f"[{self.status_code}] {message}"


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str
    ) -> Any:
        """The model's answer, constrained to `schema` and parsed from JSON."""
        ...

    def close(self) -> None: ...


class OpenAICompatibleProvider:
    """A `/chat/completions` API with structured outputs (`json_schema`)."""

    name = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        headers: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        backoff_seconds: float = 1.0,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self._extra_body = extra_body or {}
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        all_headers = dict(headers or {})
        if api_key:
            all_headers["Authorization"] = f"Bearer {api_key}"
        self._http = httpx2.Client(
            base_url=base_url, timeout=timeout, headers=all_headers, transport=transport
        )

    def close(self) -> None:
        self._http.close()

    def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str
    ) -> Any:
        body = {
            **self._extra_body,
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
        }
        data = self._post("chat/completions", body)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("Unexpected response from the model API") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMError("The model returned an empty answer")
        return _parse_json(content)

    def _post(self, path: str, body: dict[str, Any]) -> Any:
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self._http.post(path, json=body)
            except httpx2.TransportError as exc:
                if attempt > self._max_retries:
                    raise LLMError(f"{self.name} unreachable: {exc}") from exc
                self._wait(attempt, None, str(exc))
                continue
            if response.status_code in RETRY_STATUSES and attempt <= self._max_retries:
                self._wait(
                    attempt,
                    response.headers.get("Retry-After"),
                    f"HTTP {response.status_code}",
                )
                continue
            if response.is_error:
                raise LLMError(
                    _error_message(response), status_code=response.status_code
                )
            try:
                return response.json()
            except ValueError as exc:
                raise LLMError("The model API did not return JSON") from exc

    def _wait(self, attempt: int, retry_after: str | None, reason: str) -> None:
        delay = self._backoff_seconds * 2 ** (attempt - 1)
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        logger.warning("Retrying %s request in %.1fs (%s)", self.name, delay, reason)
        self._sleep(delay)


class OpenRouterProvider(OpenAICompatibleProvider):
    name = "openrouter"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://openrouter.ai/api/v1",
        **kwargs: Any,
    ) -> None:
        if not api_key:
            raise LLMError("OpenRouter is not configured (set OPENROUTER_API_KEY)")
        super().__init__(
            base_url=base_url,
            model=model,
            api_key=api_key,
            headers={"X-Title": "bank_poc"},
            # Only route to providers that honour the JSON schema and do not
            # store the prompts
            extra_body={
                "provider": {"require_parameters": True, "data_collection": "deny"}
            },
            **kwargs,
        )


class LlamaCppProvider(OpenAICompatibleProvider):
    """The llama.cpp server (`llama-server`); it runs locally, without a key."""

    name = "llamacpp"


def create_llm_provider(settings: Settings) -> LLMProvider | None:
    """The configured provider, or None when AI categorization is disabled."""
    timeout = settings.llm_timeout_seconds
    match settings.llm_provider:
        case "openrouter":
            return OpenRouterProvider(
                api_key=settings.openrouter_api_key,
                model=settings.openrouter_model,
                base_url=settings.openrouter_base_url,
                timeout=timeout,
            )
        case "llamacpp":
            return LlamaCppProvider(
                base_url=settings.llamacpp_base_url,
                model=settings.llamacpp_model,
                timeout=timeout,
            )
        case "none":
            return None


def _parse_json(content: str) -> Any:
    text = content.strip()
    if fenced := _CODE_FENCE.match(text):
        text = fenced.group(1)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise LLMError("The model answer is not valid JSON") from exc


def _error_message(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    message: Any = None
    if isinstance(body, dict):
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else error
    text = str(message or response.reason_phrase or "Request failed")
    return text[:ERROR_MESSAGE_MAX_LENGTH]
