import pytest
import requests

from saas_sync.client import ApiError, AuthError, NotFoundError, RateLimitExceeded
from tests.conftest import API

URL = f"{API}/repos/o/r"


def test_success_returns_response_and_tracks_quota(client, mocked):
    mocked.get(URL, json={"ok": True}, headers={"X-RateLimit-Remaining": "59"})
    assert client.get("/repos/o/r").json() == {"ok": True}
    assert client.request_count == 1
    assert client.last_rate_limit_remaining == 59


def test_sends_auth_and_github_headers(mocked, sleeps):
    from saas_sync import github
    from saas_sync.auth import TokenAuth

    c = github.make_client(TokenAuth("tok"), sleep=sleeps)
    mocked.get(URL, json={})
    c.get("/repos/o/r")
    sent = mocked.calls[0].request.headers
    assert sent["Authorization"] == "Bearer tok"
    assert sent["X-GitHub-Api-Version"] == "2022-11-28"


def test_retries_server_errors_with_exponential_backoff(client, mocked, sleeps):
    mocked.get(URL, status=502)
    mocked.get(URL, status=503)
    mocked.get(URL, json={"ok": True})
    assert client.get("/repos/o/r").json() == {"ok": True}
    assert sleeps.calls == [1.0, 2.0]


def test_gives_up_after_max_retries(client, mocked, sleeps):
    mocked.get(URL, status=500)
    with pytest.raises(ApiError) as err:
        client.get("/repos/o/r")
    assert err.value.status == 500
    assert sleeps.calls == [1.0, 2.0, 4.0]
    assert len(mocked.calls) == 4  # first try + 3 retries


def test_retries_network_errors(client, mocked, sleeps):
    mocked.get(URL, body=requests.ConnectionError("reset"))
    mocked.get(URL, json={"ok": True})
    assert client.get("/repos/o/r").json() == {"ok": True}
    assert sleeps.calls == [1.0]


def test_waits_for_primary_rate_limit_reset(client, mocked, sleeps):
    # clock() is 1000, reset at 1030 -> wait 30s (+1s safety margin)
    mocked.get(URL, status=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1030"})
    mocked.get(URL, json={"ok": True})
    assert client.get("/repos/o/r").json() == {"ok": True}
    assert sleeps.calls == [31.0]


def test_honours_retry_after_for_secondary_limits(client, mocked, sleeps):
    mocked.get(URL, status=429, headers={"Retry-After": "7"})
    mocked.get(URL, json={})
    client.get("/repos/o/r")
    assert sleeps.calls == [7.0]


def test_refuses_to_wait_too_long_for_rate_limit(client, mocked, sleeps):
    mocked.get(URL, status=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "99999"})
    with pytest.raises(RateLimitExceeded):
        client.get("/repos/o/r")
    assert sleeps.calls == []


def test_401_fails_fast_without_retry(client, mocked, sleeps):
    mocked.get(URL, status=401, json={"message": "Bad credentials"})
    with pytest.raises(AuthError, match="Bad credentials"):
        client.get("/repos/o/r")
    assert sleeps.calls == []


def test_404_raises_not_found(client, mocked):
    mocked.get(URL, status=404, json={"message": "Not Found"})
    with pytest.raises(NotFoundError):
        client.get("/repos/o/r")


def test_plain_403_is_permission_error_not_rate_limit(client, mocked, sleeps):
    mocked.get(URL, status=403, json={"message": "Resource not accessible"},
               headers={"X-RateLimit-Remaining": "4000"})
    with pytest.raises(ApiError) as err:
        client.get("/repos/o/r")
    assert err.value.status == 403
    assert sleeps.calls == []


def test_paginate_follows_link_header(client, mocked):
    page2 = f"{API}/repos/o/r/issues?page=2"
    mocked.get(f"{API}/repos/o/r/issues", json=[1, 2],
               headers={"Link": f'<{page2}>; rel="next", <{page2}>; rel="last"'})
    mocked.get(page2, json=[3])
    assert list(client.paginate("/repos/o/r/issues", {"per_page": 2})) == [[1, 2], [3]]
    assert "per_page=2" in mocked.calls[0].request.url
