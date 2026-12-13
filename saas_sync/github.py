"""GitHub source: repository, issues, pull_requests and commits streams.

Three sync strategies are shown on purpose:
* repository    - full refresh (a single object, re-read every run)
* issues        - incremental, server-side filter (`since` query parameter)
* commits       - incremental, server-side filter (`since`), newest first
* pull_requests - incremental, client-side: the API has no `since`, so we
                  sort by `updated` descending and stop at the saved cursor
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

from .auth import Auth
from .client import ApiClient, ApiError
from .streams import Column, Stream, dig

API_URL = "https://api.github.com"
PAGE_SIZE = 100


def make_client(auth: Auth, **kwargs: Any) -> ApiClient:
    return ApiClient(
        API_URL,
        auth,
        extra_headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "saas-sync-connector",
        },
        **kwargs,
    )


def check_connection(client: ApiClient) -> dict[str, Any]:
    """Like a "Test connection" button: verify credentials and show quota."""
    core = client.get("/rate_limit").json()["resources"]["core"]
    return {
        "auth": client.auth.name,
        "limit": core["limit"],
        "remaining": core["remaining"],
        "resets_at": datetime.fromtimestamp(core["reset"], timezone.utc).isoformat(),
    }


class GitHubStream(Stream):
    def __init__(self, repo: str):
        owner, sep, name = repo.partition("/")
        if not sep or not owner or not name or "/" in name:
            raise ValueError(f"repo must look like 'owner/name', got {repo!r}")
        self.repo = repo

    @property
    def state_key(self) -> str:
        return f"{self.repo}:{self.name}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.repo!r})"


class RepositoryStream(GitHubStream):
    name = "repositories"
    primary_key = ("id",)
    columns = (
        Column("id", "integer"),
        Column("repo", "text"),
        Column("description", "text"),
        Column("language", "text"),
        Column("stars", "integer"),
        Column("forks", "integer"),
        Column("open_issues", "integer"),
        Column("default_branch", "text"),
        Column("pushed_at", "timestamp"),
        Column("updated_at", "timestamp"),
    )

    def read(self, client: ApiClient, cursor: str | None) -> Iterator[dict[str, Any]]:
        item = client.get(f"/repos/{self.repo}").json()
        yield {
            "id": item["id"],
            "repo": item["full_name"],
            "description": item.get("description"),
            "language": item.get("language"),
            "stars": item.get("stargazers_count"),
            "forks": item.get("forks_count"),
            "open_issues": item.get("open_issues_count"),
            "default_branch": item.get("default_branch"),
            "pushed_at": item.get("pushed_at"),
            "updated_at": item.get("updated_at"),
        }


class IssuesStream(GitHubStream):
    name = "issues"
    primary_key = ("id",)
    cursor_field = "updated_at"
    columns = (
        Column("id", "integer"),
        Column("repo", "text"),
        Column("number", "integer"),
        Column("title", "text"),
        Column("state", "text"),
        Column("author", "text"),
        Column("labels", "text"),
        Column("comments", "integer"),
        Column("created_at", "timestamp"),
        Column("updated_at", "timestamp"),
        Column("closed_at", "timestamp"),
        Column("html_url", "text"),
    )

    def read(self, client: ApiClient, cursor: str | None) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"state": "all", "sort": "updated", "direction": "asc", "per_page": PAGE_SIZE}
        if cursor:
            params["since"] = cursor
        for page in client.paginate(f"/repos/{self.repo}/issues", params):
            for item in page:
                if "pull_request" in item:  # GitHub's issues endpoint also returns PRs
                    continue
                yield {
                    "id": item["id"],
                    "repo": self.repo,
                    "number": item["number"],
                    "title": item["title"],
                    "state": item["state"],
                    "author": dig(item, "user.login"),
                    "labels": ",".join(label["name"] for label in item.get("labels") or []),
                    "comments": item.get("comments"),
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "closed_at": item.get("closed_at"),
                    "html_url": item.get("html_url"),
                }


class PullRequestsStream(GitHubStream):
    name = "pull_requests"
    primary_key = ("id",)
    cursor_field = "updated_at"
    columns = (
        Column("id", "integer"),
        Column("repo", "text"),
        Column("number", "integer"),
        Column("title", "text"),
        Column("state", "text"),
        Column("author", "text"),
        Column("draft", "boolean"),
        Column("base_ref", "text"),
        Column("head_ref", "text"),
        Column("created_at", "timestamp"),
        Column("updated_at", "timestamp"),
        Column("closed_at", "timestamp"),
        Column("merged_at", "timestamp"),
        Column("html_url", "text"),
    )

    def read(self, client: ApiClient, cursor: str | None) -> Iterator[dict[str, Any]]:
        params = {"state": "all", "sort": "updated", "direction": "desc", "per_page": PAGE_SIZE}
        for page in client.paginate(f"/repos/{self.repo}/pulls", params):
            for item in page:
                if cursor and item["updated_at"] < cursor:
                    return  # everything after this is older than the last sync
                yield {
                    "id": item["id"],
                    "repo": self.repo,
                    "number": item["number"],
                    "title": item["title"],
                    "state": item["state"],
                    "author": dig(item, "user.login"),
                    "draft": bool(item.get("draft")),
                    "base_ref": dig(item, "base.ref"),
                    "head_ref": dig(item, "head.ref"),
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "closed_at": item.get("closed_at"),
                    "merged_at": item.get("merged_at"),
                    "html_url": item.get("html_url"),
                }


class CommitsStream(GitHubStream):
    name = "commits"
    primary_key = ("repo", "sha")  # the same sha can exist in a fork
    cursor_field = "committed_at"
    columns = (
        Column("repo", "text"),
        Column("sha", "text"),
        Column("author_name", "text"),
        Column("author_login", "text"),
        Column("message", "text"),
        Column("committed_at", "timestamp"),
        Column("html_url", "text"),
    )

    def read(self, client: ApiClient, cursor: str | None) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"per_page": PAGE_SIZE}
        if cursor:
            params["since"] = cursor
        try:
            for page in client.paginate(f"/repos/{self.repo}/commits", params):
                for item in page:
                    message = dig(item, "commit.message") or ""
                    yield {
                        "repo": self.repo,
                        "sha": item["sha"],
                        "author_name": dig(item, "commit.author.name"),
                        "author_login": dig(item, "author.login"),
                        "message": message.splitlines()[0] if message else "",
                        "committed_at": dig(item, "commit.committer.date"),
                        "html_url": item.get("html_url"),
                    }
        except ApiError as exc:
            if exc.status == 409:  # "Git Repository is empty."
                return
            raise


STREAMS: dict[str, type[GitHubStream]] = {
    cls.name: cls for cls in (RepositoryStream, IssuesStream, PullRequestsStream, CommitsStream)
}


def build_streams(repos: list[str], stream_names: list[str]) -> list[GitHubStream]:
    unknown = [n for n in stream_names if n not in STREAMS]
    if unknown:
        raise ValueError(f"unknown stream(s) {unknown}; choose from {sorted(STREAMS)}")
    return [STREAMS[name](repo) for repo in repos for name in stream_names]
