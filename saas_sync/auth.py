"""Authentication strategies.

Each strategy only knows how to produce request headers, so the HTTP client
never needs to care which kind of auth a source uses (Strategy pattern).
"""
from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from collections.abc import Mapping


class Auth(ABC):
    @abstractmethod
    def headers(self) -> dict[str, str]:
        """Headers to attach to every outgoing request."""

    @property
    def name(self) -> str:
        return type(self).__name__


class NoAuth(Auth):
    def headers(self) -> dict[str, str]:
        return {}


class TokenAuth(Auth):
    """Bearer token, e.g. a GitHub personal access token."""

    def __init__(self, token: str):
        if not token:
            raise ValueError("token must not be empty")
        self._token = token

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def __repr__(self) -> str:  # never leak secrets into logs
        return "TokenAuth(token=***)"


class BasicAuth(Auth):
    """HTTP Basic auth: base64("username:password")."""

    def __init__(self, username: str, password: str):
        if not username or not password:
            raise ValueError("username and password must not be empty")
        self._username = username
        self._password = password

    def headers(self) -> dict[str, str]:
        raw = f"{self._username}:{self._password}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}

    def __repr__(self) -> str:
        return f"BasicAuth(username={self._username!r}, password=***)"


def auth_from_env(env: Mapping[str, str]) -> Auth:
    """Pick an auth strategy from environment variables.

    GITHUB_USERNAME + GITHUB_TOKEN -> Basic auth
    GITHUB_TOKEN only              -> Bearer token
    neither                        -> anonymous (60 requests/hour on GitHub)
    """
    token = env.get("GITHUB_TOKEN", "").strip()
    username = env.get("GITHUB_USERNAME", "").strip()
    if token and username:
        return BasicAuth(username, token)
    if token:
        return TokenAuth(token)
    return NoAuth()
