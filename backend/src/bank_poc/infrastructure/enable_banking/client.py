"""HTTP client for the Enable Banking API (JWT RS256 auth, retries, typed responses)."""

import logging
import time
from collections.abc import Callable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx2
import jwt

from bank_poc.application.ports.bank_gateway import BankGatewayError
from bank_poc.config import Settings
from bank_poc.infrastructure.enable_banking.schemas import (
    Aspsp,
    AuthorizeSessionResponse,
    SessionInfo,
    StartAuthorizationResponse,
    TransactionsPage,
)

logger = logging.getLogger(__name__)

TOKEN_TTL_SECONDS = 3600
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_PAGES = 1000
SESSION_ERRORS = frozenset(
    {"EXPIRED_SESSION", "REVOKED_SESSION", "CLOSED_SESSION", "SESSION_DOES_NOT_EXIST"}
)
REVOKED_ERRORS = frozenset({"REVOKED_SESSION", "CLOSED_SESSION"})


class EnableBankingError(BankGatewayError):
    def __init__(
        self, message: str, *, status_code: int | None = None, error: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error = error

    @property
    def session_invalid(self) -> bool:
        """The bank consent is no longer usable and must be re-authorized."""
        return self.error in SESSION_ERRORS

    @property
    def consent_lost(self) -> bool:
        return self.session_invalid

    @property
    def consent_revoked(self) -> bool:
        return self.error in REVOKED_ERRORS

    def __str__(self) -> str:
        message = str(self.args[0])
        if self.status_code is None:
            return message
        code = f" {self.error}" if self.error else ""
        return f"[{self.status_code}{code}] {message}"


class EnableBankingClient:
    def __init__(
        self,
        app_id: str,
        private_key: str,
        *,
        base_url: str = "https://api.enablebanking.com",
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._app_id = app_id
        self._private_key = private_key
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._http = httpx2.Client(
            base_url=base_url, timeout=timeout, transport=transport
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> EnableBankingClient:
        if not settings.enable_banking_app_id or not settings.enable_banking_key:
            raise EnableBankingError(
                "Enable Banking is not configured "
                "(set ENABLE_BANKING_APP_ID and ENABLE_BANKING_KEY)"
            )
        key = Path(settings.enable_banking_key).read_text(encoding="utf-8")
        return cls(
            settings.enable_banking_app_id,
            key,
            base_url=settings.enable_banking_base_url,
        )

    def close(self) -> None:
        self._http.close()

    # --- API operations ---

    def get_aspsps(self, country: str) -> list[Aspsp]:
        data = self._request("GET", "/aspsps", params={"country": country})
        return [Aspsp.model_validate(item) for item in data["aspsps"]]

    def start_authorization(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        state: str,
        redirect_url: str,
    ) -> StartAuthorizationResponse:
        body = {
            "access": {"valid_until": valid_until.isoformat()},
            "aspsp": {"name": aspsp_name, "country": aspsp_country},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": "personal",
            "language": "es",
        }
        data = self._request("POST", "/auth", json=body)
        return StartAuthorizationResponse.model_validate(data)

    def create_session(self, code: str) -> AuthorizeSessionResponse:
        data = self._request("POST", "/sessions", json={"code": code})
        return AuthorizeSessionResponse.model_validate(data)

    def get_session(self, session_id: str) -> SessionInfo:
        data = self._request("GET", f"/sessions/{session_id}")
        return SessionInfo.model_validate(data)

    def get_transactions_page(
        self,
        account_uid: str,
        *,
        date_from: date | None = None,
        continuation_key: str | None = None,
    ) -> TransactionsPage:
        params: dict[str, str] = {}
        if date_from:
            params["date_from"] = date_from.isoformat()
        else:
            # Full history: let Enable Banking find the longest available period
            params["strategy"] = "longest"
        if continuation_key:
            params["continuation_key"] = continuation_key
        data = self._request(
            "GET", f"/accounts/{account_uid}/transactions", params=params
        )
        return TransactionsPage.model_validate(data)

    def iter_transactions(
        self, account_uid: str, *, date_from: date | None = None
    ) -> Iterator[dict[str, Any]]:
        """Yield raw transactions, following `continuation_key` pagination."""
        continuation_key: str | None = None
        seen_keys: set[str] = set()
        for _ in range(MAX_PAGES):
            page = self.get_transactions_page(
                account_uid, date_from=date_from, continuation_key=continuation_key
            )
            yield from page.transactions
            continuation_key = page.continuation_key
            if not continuation_key:
                return
            if continuation_key in seen_keys:
                raise EnableBankingError("Pagination loop: continuation key repeated")
            seen_keys.add(continuation_key)
        raise EnableBankingError(f"Pagination exceeded {MAX_PAGES} pages")

    # --- Internals ---

    def _auth_token(self) -> str:
        now = time.time()
        if self._token is None or now >= self._token_expires_at - 60:
            issued_at = int(now)
            self._token = jwt.encode(
                {
                    "iss": "enablebanking.com",
                    "aud": "api.enablebanking.com",
                    "iat": issued_at,
                    "exp": issued_at + TOKEN_TTL_SECONDS,
                },
                self._private_key,
                algorithm="RS256",
                headers={"kid": self._app_id, "typ": "JWT"},
            )
            self._token_expires_at = issued_at + TOKEN_TTL_SECONDS
        return self._token

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        attempt = 0
        while True:
            attempt += 1
            headers = {"Authorization": "Bearer " + self._auth_token()}
            try:
                response = self._http.request(
                    method, path, params=params, json=json, headers=headers
                )
            except httpx2.TransportError as exc:
                if attempt > self._max_retries:
                    raise EnableBankingError(f"Network error: {exc}") from exc
                self._wait(attempt, None, f"{method} {path}: {exc}")
                continue

            if response.status_code in RETRY_STATUSES and attempt <= self._max_retries:
                self._wait(
                    attempt,
                    response.headers.get("Retry-After"),
                    f"{method} {path}: HTTP {response.status_code}",
                )
                continue
            if response.is_error:
                raise _error_from_response(response)
            return response.json()

    def _wait(self, attempt: int, retry_after: str | None, reason: str) -> None:
        delay = self._backoff_seconds * 2 ** (attempt - 1)
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        logger.warning("Retrying Enable Banking request in %.1fs (%s)", delay, reason)
        self._sleep(delay)


def _error_from_response(response: httpx2.Response) -> EnableBankingError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = body.get("message") or response.reason_phrase or "Request failed"
    detail = body.get("detail")
    if detail:
        message = f"{message}: {detail}"
    return EnableBankingError(
        message, status_code=response.status_code, error=body.get("error")
    )
