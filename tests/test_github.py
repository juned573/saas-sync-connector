import pytest
from responses import matchers

from saas_sync import github
from saas_sync.client import ApiError
from tests.conftest import API, commit, issue, pull, repo_payload


def test_issues_skip_pull_requests_and_flatten_fields(client, mocked):
    mocked.get(f"{API}/repos/o/r/issues", json=[
        issue(1, "2026-03-01T00:00:00Z", labels=("bug", "help wanted")),
        issue(2, "2026-03-02T00:00:00Z", pr=True),
    ])
    records = list(github.IssuesStream("o/r").read(client, None))
    assert len(records) == 1
    assert records[0]["author"] == "user1"
    assert records[0]["labels"] == "bug,help wanted"
    assert records[0]["repo"] == "o/r"


def test_issues_send_since_when_cursor_given(client, mocked):
    mocked.get(f"{API}/repos/o/r/issues", json=[], match=[matchers.query_param_matcher(
        {"state": "all", "sort": "updated", "direction": "asc", "per_page": "100",
         "since": "2026-03-01T00:00:00Z"})])
    assert list(github.IssuesStream("o/r").read(client, "2026-03-01T00:00:00Z")) == []


def test_pull_requests_stop_at_cursor(client, mocked):
    page2 = f"{API}/repos/o/r/pulls?page=2"
    mocked.get(f"{API}/repos/o/r/pulls", json=[pull(3, "2026-03-03T00:00:00Z"), pull(2, "2026-03-02T00:00:00Z")],
               headers={"Link": f'<{page2}>; rel="next"'})
    mocked.get(page2, json=[pull(1, "2026-02-01T00:00:00Z"), pull(0, "2026-01-01T00:00:00Z")])
    records = list(github.PullRequestsStream("o/r").read(client, "2026-03-01T00:00:00Z"))
    assert [r["id"] for r in records] == [3, 2]
    assert records[0]["head_ref"] == "feature-3"
    assert len(mocked.calls) == 2  # read page 2, saw old data, stopped


def test_commits_keep_first_line_of_message(client, mocked):
    mocked.get(f"{API}/repos/o/r/commits", json=[commit("abc", "2026-03-01T00:00:00Z")])
    [record] = github.CommitsStream("o/r").read(client, None)
    assert record["message"] == "Commit abc"
    assert record["committed_at"] == "2026-03-01T00:00:00Z"


def test_commits_on_empty_repo_yield_nothing(client, mocked):
    mocked.get(f"{API}/repos/o/r/commits", status=409, json={"message": "Git Repository is empty."})
    assert list(github.CommitsStream("o/r").read(client, None)) == []


def test_commits_other_errors_propagate(client, mocked):
    mocked.get(f"{API}/repos/o/r/commits", status=403, json={"message": "nope"})
    with pytest.raises(ApiError):
        list(github.CommitsStream("o/r").read(client, None))


def test_repository_stream(client, mocked):
    mocked.get(f"{API}/repos/o/r", json=repo_payload())
    [record] = github.RepositoryStream("o/r").read(client, None)
    assert record["stars"] == 10 and record["repo"] == "o/r"


@pytest.mark.parametrize("bad", ["noslash", "/r", "o/", "a/b/c"])
def test_bad_repo_names_rejected(bad):
    with pytest.raises(ValueError):
        github.IssuesStream(bad)


def test_build_streams_rejects_unknown_stream():
    with pytest.raises(ValueError, match="unknown stream"):
        github.build_streams(["o/r"], ["issues", "wiki"])


def test_build_streams_makes_one_per_repo_and_stream():
    streams = github.build_streams(["a/b", "c/d"], ["issues", "commits"])
    assert [s.state_key for s in streams] == ["a/b:issues", "a/b:commits", "c/d:issues", "c/d:commits"]


def test_check_connection(client, mocked):
    mocked.get(f"{API}/rate_limit", json={"resources": {"core": {"limit": 60, "remaining": 58, "reset": 0}}})
    info = github.check_connection(client)
    assert info["remaining"] == 58 and info["auth"] == "NoAuth"
