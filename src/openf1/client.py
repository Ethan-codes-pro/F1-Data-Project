"""HTTP client that caches every successful OpenF1 response in Supabase."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import wait_base

from openf1.fingerprint import canonicalize_params, fingerprint
from openf1.rate_limit import DualWindowRateLimiter
from openf1.supabase_store import SupabaseStore

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class PermanentRequestError(Exception):
    """A request that should not be retried at the job level (4xx, or retries exhausted)."""


class RetryableHttpError(Exception):
    """429 or 5xx response. Retried with exponential backoff plus Retry-After."""

    def __init__(self, status_code: int, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.retry_after = retry_after


def _query_component(key: str, value: Any) -> str:
    """Format one OpenF1 filter.

    Comparison filters are ``field>=value``, not ``field>==value``. Equality filters
    are ordinary ``field=value``. An extra ``=`` turns ``date<`` into ``date<=``.
    """
    text = str(value)
    if any(operator in key for operator in (">=", "<=", ">", "<")):
        return f"{key}{text}"
    return f"{key}={text}"


def _retry_after_seconds(response: httpx.Response) -> float | None:
    header = response.headers.get("Retry-After")
    if not header:
        return None
    try:
        return max(0.0, float(header))
    except ValueError:
        return None


class OpenF1Client:
    def __init__(
        self,
        store: SupabaseStore,
        limiter: DualWindowRateLimiter,
        base_url: str = "https://api.openf1.org/v1",
        http: httpx.Client | None = None,
        retry_attempts: int = 5,
        retry_wait: wait_base | None = None,
    ) -> None:
        self._store = store
        self._limiter = limiter
        self._base_url = base_url.rstrip("/")
        self._request_with_retries = retry(
            retry=retry_if_exception_type((RetryableHttpError, httpx.TransportError)),
            wait=retry_wait or wait_exponential(multiplier=1, min=1, max=60),
            stop=stop_after_attempt(retry_attempts),
            reraise=True,
        )(self._request_once)
        self._http = http or httpx.Client(
            headers={
                "User-Agent": "f1-openf1-ingestion/0.1",
                "Accept": "application/json",
            },
            timeout=120.0,
            follow_redirects=True,
        )
        self._owns_http = http is None

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def fetch(self, endpoint: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        canonical = canonicalize_params(params)
        digest = fingerprint(endpoint, canonical)
        cached = self._store.get_cached_body(digest)
        if cached is not None:
            logger.debug("cache hit endpoint=%s fingerprint=%s", endpoint, digest[:12])
            if not isinstance(cached, list):
                raise ValueError(f"Cached body for {endpoint} is not a list")
            return cached

        url = self._build_url(endpoint, canonical)
        response = self._request(url)
        if response.status_code == 404:
            # OpenF1 uses 404 when a session has no rows for this endpoint.
            body: list[Any] = []
        else:
            body = response.json()
            if not isinstance(body, list):
                raise ValueError(f"Expected a JSON list from {endpoint}, got {type(body).__name__}")

        self._store.save_response(
            endpoint=endpoint,
            request_url=url,
            params=canonical,
            params_fingerprint=digest,
            http_status=response.status_code,
            body=body,
        )
        logger.info(
            "fetched endpoint=%s rows=%s status=%s",
            endpoint,
            len(body),
            response.status_code,
        )
        return body

    def _build_url(self, endpoint: str, params: Mapping[str, Any]) -> str:
        # OpenF1 parses ``field>=value`` itself. Encoding the operator as ``%3E%3D``
        # or inserting a second ``=`` (``date>==value``) drops or changes the filter.
        query = "&".join(_query_component(str(key), value) for key, value in params.items())
        url = f"{self._base_url}/{endpoint}"
        if query:
            return f"{url}?{query}"
        return url

    def _request(self, url: str) -> httpx.Response:
        try:
            return self._request_with_retries(url)
        except RetryableHttpError as exc:
            raise PermanentRequestError(
                f"OpenF1 request failed with HTTP {exc.status_code} after retries: {url}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise PermanentRequestError(
                f"OpenF1 request failed with HTTP {exc.response.status_code}: {url}"
            ) from exc

    def _request_once(self, url: str) -> httpx.Response:
        self._limiter.wait()
        response = self._http.get(url)
        if response.status_code == 404:
            return response
        if response.status_code in _RETRYABLE_STATUS:
            retry_after = _retry_after_seconds(response)
            if retry_after:
                logger.warning("HTTP %s Retry-After=%s url=%s", response.status_code, retry_after, url)
                self._limiter.pause(retry_after)
            raise RetryableHttpError(response.status_code, retry_after)
        response.raise_for_status()
        return response
