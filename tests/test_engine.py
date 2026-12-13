import json

import pytest

from saas_sync import github
from saas_sync.destinations import SQLiteDestination
from saas_sync.engine import SyncEngine
from saas_sync.state import StateStore
from tests.conftest import API, commit, issue, pull, repo_payload


@pytest.fixture
def dest(tmp_path):
    with SQLiteDestination(str(tmp_path / "out.db")) as d:
        yield d


def count(dest, table):
    return dest.conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def test_first_sync_loads_everything_and_saves_cursors(client, mocked, dest, tmp_path):
    mocked.get(f"{API}/repos/o/r", json=repo_payload())
    mocked.get(f"{API}/repos/o/r/issues", json=[issue(1, "2026-03-01T00:00:00Z"), issue(2, "2026-03-05T00:00:00Z")])
    mocked.get(f"{API}/repos/o/r/pulls", json=[pull(10, "2026-03-04T00:00:00Z")])
    mocked.get(f"{API}/repos/o/r/commits", json=[commit("b", "2026-03-06T00:00:00Z"), commit("a", "2026-03-02T00:00:00Z")])

    state = StateStore(tmp_path / "state.json")
    results = SyncEngine(client, dest, state, workers=4).run(github.build_streams(["o/r"], list(github.STREAMS)))

    assert all(r.ok for r in results)
    assert {r.stream: r.records for r in results} == {
        "repositories": 1, "issues": 2, "pull_requests": 1, "commits": 2}
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved == {
        "o/r:issues": "2026-03-05T00:00:00Z",
        "o/r:pull_requests": "2026-03-04T00:00:00Z",
        "o/r:commits": "2026-03-06T00:00:00Z",  # max, even though commits arrive newest-first
    }


def test_second_sync_is_incremental_and_upserts(client, mocked, dest, tmp_path):
    state = StateStore(tmp_path / "state.json")
    state.set("o/r:issues", "2026-03-05T00:00:00Z")
    dest.ensure_table(github.IssuesStream("o/r"))
    dest.upsert(github.IssuesStream("o/r"), [{"id": 2, "repo": "o/r", "title": "stale"}])

    mocked.get(f"{API}/repos/o/r/issues", json=[issue(2, "2026-03-05T00:00:00Z"), issue(3, "2026-03-09T00:00:00Z")])
    [result] = SyncEngine(client, dest, state).run([github.IssuesStream("o/r")])

    assert "since=2026-03-05" in mocked.calls[0].request.url
    assert result.records == 2
    assert count(dest, "issues") == 2  # issue 2 updated in place, issue 3 added
    assert state.get("o/r:issues") == "2026-03-09T00:00:00Z"


def test_full_refresh_ignores_saved_cursor(client, mocked, dest):
    state = StateStore(None)
    state.set("o/r:issues", "2026-03-05T00:00:00Z")
    mocked.get(f"{API}/repos/o/r/issues", json=[])
    SyncEngine(client, dest, state, full_refresh=True).run([github.IssuesStream("o/r")])
    assert "since" not in mocked.calls[0].request.url


def test_start_date_used_when_newer_than_cursor(client, dest):
    state = StateStore(None)
    state.set("o/r:issues", "2026-01-01T00:00:00Z")
    engine = SyncEngine(client, dest, state, start_date="2026-02-01T00:00:00Z")
    assert engine.starting_cursor(github.IssuesStream("o/r")) == "2026-02-01T00:00:00Z"
    assert engine.starting_cursor(github.RepositoryStream("o/r")) is None


def test_one_failing_stream_does_not_stop_others(client, mocked, dest):
    state = StateStore(None)
    mocked.get(f"{API}/repos/o/missing/issues", status=404, json={"message": "Not Found"})
    mocked.get(f"{API}/repos/o/r/issues", json=[issue(1, "2026-03-01T00:00:00Z")])
    results = SyncEngine(client, dest, state, workers=2).run(github.build_streams(["o/missing", "o/r"], ["issues"]))

    by_key = {r.state_key: r for r in results}
    assert "NotFoundError" in by_key["o/missing:issues"].error
    assert by_key["o/r:issues"].ok and by_key["o/r:issues"].records == 1
    assert state.get("o/missing:issues") is None  # cursor never advanced on failure


def test_batches_are_flushed(client, mocked, dest):
    mocked.get(f"{API}/repos/o/r/issues", json=[issue(i, f"2026-03-0{i}T00:00:00Z") for i in range(1, 6)])
    [result] = SyncEngine(client, dest, StateStore(None), batch_size=2).run([github.IssuesStream("o/r")])
    assert result.records == 5 and count(dest, "issues") == 5


def test_max_records_truncates_and_keeps_cursor_unsaved(client, mocked, dest):
    state = StateStore(None)
    mocked.get(f"{API}/repos/o/r/commits", json=[commit(str(i), f"2026-03-0{9 - i}T00:00:00Z") for i in range(5)])
    [result] = SyncEngine(client, dest, state, max_records=2).run([github.CommitsStream("o/r")])
    assert result.truncated and result.records == 2
    assert state.get("o/r:commits") is None


@pytest.mark.parametrize("kwargs", [{"workers": 0}, {"batch_size": 0}, {"max_records": 0}])
def test_invalid_settings_rejected(client, dest, kwargs):
    with pytest.raises(ValueError):
        SyncEngine(client, dest, StateStore(None), **kwargs)
