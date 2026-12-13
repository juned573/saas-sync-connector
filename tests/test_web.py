import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from saas_sync import web  # noqa: E402
from tests.conftest import API, commit, issue  # noqa: E402


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return TestClient(web.app)


def test_index_and_health(app_client):
    assert "Run live sync" in app_client.get("/").text
    assert app_client.get("/api/health").json()["status"] == "ok"


@pytest.mark.parametrize("body", [
    {"repos": []},
    {"repos": ["not a repo"]},
    {"repos": ["a/b", "c/d", "e/f", "g/h"]},
    {"repos": ["a/b"], "streams": ["wiki"]},
    {"repos": ["a/b"], "days": 365},
])
def test_sync_validates_input(app_client, body):
    assert app_client.post("/api/sync", json=body).status_code == 422


def test_sync_runs_twice_and_returns_samples(app_client, mocked):
    mocked.get(f"{API}/repos/o/r/issues", json=[issue(1, "2099-01-01T00:00:00Z"), issue(2, "2099-01-02T00:00:00Z")])
    mocked.get(f"{API}/repos/o/r/commits", json=[commit("a", "2099-01-03T00:00:00Z")])
    res = app_client.post("/api/sync", json={"repos": ["o/r"], "streams": ["issues", "commits"], "days": 7})
    assert res.status_code == 200
    data = res.json()
    assert [r["records"] for r in data["runs"][0]["results"]] == [2, 1]
    assert data["state"] == {"o/r:issues": "2099-01-02T00:00:00Z", "o/r:commits": "2099-01-03T00:00:00Z"}
    assert any("since=2099-01-02" in c.request.url for c in mocked.calls)  # run 2 used the saved cursor
    assert data["samples"]["issues"]["total"] == 2
    assert data["samples"]["issues"]["rows"][0][0] == 2  # newest first


def test_sync_reports_stream_failures_without_500(app_client, mocked):
    mocked.get(f"{API}/repos/o/missing/issues", status=404, json={"message": "Not Found"})
    res = app_client.post("/api/sync", json={"repos": ["o/missing"], "streams": ["issues"]})
    assert res.status_code == 200
    assert "NotFoundError" in res.json()["runs"][0]["results"][0]["error"]
