import os

import pytest

from saas_sync import github
from saas_sync.destinations import (
    PostgresDestination,
    SQLiteDestination,
    destination_from_url,
)


def rows(dest, sql):
    cur = dest.conn.cursor()
    cur.execute(sql)
    return cur.fetchall()


@pytest.fixture
def sqlite(tmp_path):
    with SQLiteDestination(str(tmp_path / "t.db")) as dest:
        yield dest


def test_upsert_inserts_then_updates_without_duplicates(sqlite):
    stream = github.IssuesStream("o/r")
    sqlite.ensure_table(stream)
    sqlite.upsert(stream, [{"id": 1, "repo": "o/r", "title": "old", "state": "open"}])
    sqlite.upsert(stream, [{"id": 1, "repo": "o/r", "title": "new", "state": "closed"},
                           {"id": 2, "repo": "o/r", "title": "other", "state": "open"}])
    assert rows(sqlite, 'SELECT id, title, state FROM "issues" ORDER BY id') == [
        (1, "new", "closed"), (2, "other", "open")]


def test_composite_primary_key(sqlite):
    stream = github.CommitsStream("o/r")
    sqlite.ensure_table(stream)
    sqlite.upsert(stream, [{"repo": "o/r", "sha": "abc"}, {"repo": "fork/r", "sha": "abc"}])
    assert rows(sqlite, 'SELECT COUNT(*) FROM "commits"') == [(2,)]


def test_ensure_table_is_idempotent(sqlite):
    stream = github.PullRequestsStream("o/r")
    sqlite.ensure_table(stream)
    sqlite.ensure_table(stream)


def test_empty_batch_is_a_no_op(sqlite):
    assert sqlite.upsert(github.IssuesStream("o/r"), []) == 0


def test_upsert_sql_shape():
    sql = SQLiteDestination(":memory:").upsert_sql(github.CommitsStream("o/r"))
    assert 'ON CONFLICT ("repo", "sha") DO UPDATE SET' in sql
    assert '"sha" = excluded' not in sql  # primary key columns are never updated


def test_sqlite_creates_missing_folders(tmp_path):
    SQLiteDestination(str(tmp_path / "a" / "b" / "x.db")).close()
    assert (tmp_path / "a" / "b" / "x.db").exists()


def test_destination_from_url(tmp_path):
    dest = destination_from_url(f"sqlite:///{tmp_path / 'x.db'}")
    assert isinstance(dest, SQLiteDestination)
    dest.close()
    with pytest.raises(ValueError):
        destination_from_url("mysql://nope")


@pytest.mark.skipif(not os.environ.get("POSTGRES_URL"), reason="set POSTGRES_URL to run against Postgres")
def test_postgres_round_trip():
    stream = github.PullRequestsStream("o/r")
    with PostgresDestination(os.environ["POSTGRES_URL"]) as pg:
        pg.ensure_table(stream)
        pg.conn.execute('TRUNCATE "pull_requests"')
        record = {"id": 1, "repo": "o/r", "title": "t", "draft": True,
                  "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-02T00:00:00Z"}
        pg.upsert(stream, [record])
        pg.upsert(stream, [{**record, "title": "t2"}])
        assert rows(pg, 'SELECT title, draft FROM "pull_requests"') == [("t2", True)]
