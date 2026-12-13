from __future__ import annotations

import pytest
import responses

from saas_sync import github
from saas_sync.auth import NoAuth
from saas_sync.client import RetryPolicy

API = github.API_URL


class FakeSleep:
    """Records sleeps instead of actually sleeping, so tests run instantly."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def sleeps() -> FakeSleep:
    return FakeSleep()


@pytest.fixture
def client(sleeps):
    return github.make_client(
        NoAuth(),
        retry=RetryPolicy(max_retries=3, base_delay=1.0, jitter=False),
        sleep=sleeps,
        clock=lambda: 1_000.0,
    )


@pytest.fixture
def mocked():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps


def issue(id_: int, updated: str, *, pr: bool = False, labels=("bug",)) -> dict:
    item = {
        "id": id_,
        "number": id_,
        "title": f"Issue {id_}",
        "state": "open",
        "user": {"login": f"user{id_}"},
        "labels": [{"name": n} for n in labels],
        "comments": 2,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": updated,
        "closed_at": None,
        "html_url": f"https://github.com/o/r/issues/{id_}",
    }
    if pr:
        item["pull_request"] = {"url": "..."}
    return item


def pull(id_: int, updated: str) -> dict:
    return {
        "id": id_,
        "number": id_,
        "title": f"PR {id_}",
        "state": "closed",
        "user": {"login": "dev"},
        "draft": False,
        "base": {"ref": "main"},
        "head": {"ref": f"feature-{id_}"},
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": updated,
        "closed_at": updated,
        "merged_at": updated,
        "html_url": f"https://github.com/o/r/pull/{id_}",
    }


def commit(sha: str, date: str) -> dict:
    return {
        "sha": sha,
        "commit": {
            "message": f"Commit {sha}\n\nlonger body",
            "author": {"name": "Dev"},
            "committer": {"date": date},
        },
        "author": {"login": "dev"},
        "html_url": f"https://github.com/o/r/commit/{sha}",
    }


def repo_payload() -> dict:
    return {
        "id": 42,
        "full_name": "o/r",
        "description": "demo",
        "language": "Python",
        "stargazers_count": 10,
        "forks_count": 2,
        "open_issues_count": 1,
        "default_branch": "main",
        "pushed_at": "2026-02-01T00:00:00Z",
        "updated_at": "2026-02-01T00:00:00Z",
    }
