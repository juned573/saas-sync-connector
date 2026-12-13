import json

import pytest

from saas_sync import cli
from saas_sync.state import StateStore
from tests.conftest import API, issue


def test_state_persists_across_instances(tmp_path):
    path = tmp_path / "nested" / "state.json"
    StateStore(path).set("o/r:issues", "2026-01-01T00:00:00Z")
    assert StateStore(path).get("o/r:issues") == "2026-01-01T00:00:00Z"
    assert not path.with_suffix(".json.tmp").exists()


def test_in_memory_state_writes_nothing(tmp_path):
    store = StateStore(None)
    store.set("k", "v")
    assert store.snapshot() == {"k": "v"}


def test_start_date_parsing():
    assert cli._start_date("2026-03-01") == "2026-03-01T00:00:00Z"
    with pytest.raises(Exception):
        cli._start_date("March 1")


def test_cli_sync_end_to_end(mocked, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    mocked.get(f"{API}/repos/o/r/issues", json=[issue(1, "2026-03-01T00:00:00Z")])
    code = cli.main(["sync", "--repos", "o/r", "--streams", "issues",
                     "--dest", f"sqlite:///{tmp_path / 'g.db'}", "--state", str(tmp_path / "s.json")])
    assert code == 0
    assert "o/r:issues" in capsys.readouterr().out
    assert json.loads((tmp_path / "s.json").read_text()) == {"o/r:issues": "2026-03-01T00:00:00Z"}


def test_cli_returns_nonzero_when_a_stream_fails(mocked, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    mocked.get(f"{API}/repos/o/r/issues", status=404, json={"message": "Not Found"})
    code = cli.main(["sync", "--repos", "o/r", "--streams", "issues",
                     "--dest", f"sqlite:///{tmp_path / 'g.db'}", "--state", str(tmp_path / "s.json")])
    assert code == 1


def test_cli_rejects_unknown_stream(tmp_path):
    assert cli.main(["sync", "--repos", "o/r", "--streams", "wiki",
                     "--dest", f"sqlite:///{tmp_path / 'g.db'}"]) == 2
