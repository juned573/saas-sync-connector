"""HTTP client with retries, rate-limit handling and Link-header pagination."""
from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import requests

from .auth import Auth, NoAuth

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int | None, url: str, message: str):
        super().__init__(f"{status or 'network'} error for {url}: {message}")
        self.status = status
        self.url = url


class AuthError(ApiError):
    """401: credentials missing, wrong or expired. Retrying will not help."""


class NotFoundError(ApiError):
    """404: wrong repo name, or a private repo the credentials cannot see."""


class RateLimitExceeded(ApiError):
    """Rate limited and the reset is further away than we are willing to wait."""


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 5
    base_delay: float = 1.0  # seconds, doubled on every attempt
    max_delay: float = 60.0
    max_rate_limit_wait: float = 900.0  # give up if the reset is >15 min away
    jitter: bool = True


class ApiClient:
    """Thin wrapper around requests.Session.

    * 5xx, 429 and network errors -> exponential backoff with jitter
    * 403/429 with rate-limit headers -> sleep until the limit resets
    * 401 / 404 / other 4xx -> fail fast with a typed error
    """

    def __init__(
        self,
        base_url: str,
        auth: Auth | None = None,
        *,
        session: requests.Session | None = None,
        retry: RetryPolicy = RetryPolicy(),
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        extra_headers: dict[str, str] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.auth = auth or NoAuth()
        self.session = session or requests.Session()
        self.retry = retry
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._extra_headers = extra_headers or {}
        self._lock = threading.Lock()
        self.request_count = 0
        self.last_rate_limit_remaining: int | None = None

    # -- public API ---------------------------------------------------------

    def get(self, path_or_url: str, params: dict[str, Any] | None = None) -> requests.Response:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}{path_or_url}"
        headers = {**self._extra_headers, **self.auth.headers()}
        attempt = 0
        while True:
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt >= self.retry.max_retries:
                    raise ApiError(None, url, f"gave up after {attempt} retries: {exc}") from exc
                self._backoff(attempt, f"network error ({type(exc).__name__})", url)
                attempt += 1
                continue

            self._record(resp)
            if resp.status_code < 400:
                return resp

            wait = self._rate_limit_wait(resp)
            if wait is not None:
                if wait > self.retry.max_rate_limit_wait or attempt >= self.retry.max_retries:
                    raise RateLimitExceeded(resp.status_code, url, f"rate limited, reset in {wait:.0f}s")
                log.warning("rate limited on %s, sleeping %.0fs until reset", url, wait)
                self._sleep(wait)
                attempt += 1
                continue

            if resp.status_code >= 500 or resp.status_code == 429:
                if attempt >= self.retry.max_retries:
                    raise ApiError(resp.status_code, url, f"gave up after {attempt} retries")
                self._backoff(attempt, f"HTTP {resp.status_code}", url)
                attempt += 1
                continue

            message = _error_message(resp)
            if resp.status_code == 401:
                raise AuthError(401, url, message)
            if resp.status_code == 404:
                raise NotFoundError(404, url, message)
            raise ApiError(resp.status_code, url, message)

    def paginate(self, path: str, params: dict[str, Any] | None = None) -> Iterator[Any]:
        """Yield the JSON body of every page, following `Link: <...>; rel="next"`."""
        url: str | None = path
        page_params = params
        while url:
            resp = self.get(url, page_params)
            yield resp.json()
            url = resp.links.get("next", {}).get("url")
            page_params = None  # the "next" URL already carries the query string

    # -- internals ----------------------------------------------------------

    def _record(self, resp: requests.Response) -> None:
        remaining = resp.headers.get("X-RateLimit-Remaining")
        with self._lock:
            self.request_count += 1
            if remaining is not None and remaining.isdigit():
                # threads finish out of order, so keep the lowest value seen
                value = int(remaining)
                current = self.last_rate_limit_remaining
                self.last_rate_limit_remaining = value if current is None else min(current, value)

    def _rate_limit_wait(self, resp: requests.Response) -> float | None:
        """Seconds to wait if this is a rate-limit response, else None."""
        if resp.status_code not in (403, 429):
            return None
        retry_after = resp.headers.get("Retry-After")  # secondary / abuse limits
        if retry_after:
            try:
                return float(retry_after)
            except ValueError:
                pass
        if resp.headers.get("X-RateLimit-Remaining") == "0":  # primary limit
            reset = float(resp.headers.get("X-RateLimit-Reset", "0"))
            return max(reset - self._clock(), 0.0) + 1.0
        return None  # a plain 403 means "forbidden", not "slow down"

    def _backoff(self, attempt: int, reason: str, url: str) -> None:
        delay = min(self.retry.max_delay, self.retry.base_delay * (2**attempt))
        if self.retry.jitter:
            delay *= random.uniform(0.5, 1.0)
        log.warning("%s on %s, retry %d/%d in %.1fs", reason, url, attempt + 1, self.retry.max_retries, delay)
        self._sleep(delay)


def _error_message(resp: requests.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and "message" in body:
            return str(body["message"])
    except ValueError:
        pass
    return resp.text[:200] or resp.reason or "unknown error"
