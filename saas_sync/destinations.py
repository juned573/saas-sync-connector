"""Destinations: create tables from a stream's schema and upsert records.

Upserts (INSERT ... ON CONFLICT DO UPDATE) make every load idempotent, so a
re-run or an overlapping incremental window never creates duplicates.
"""
from __future__ import annotations

import sqlite3
import threading
from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

from .streams import Stream


class Destination(ABC):
    @abstractmethod
    def ensure_table(self, stream: Stream) -> None: ...

    @abstractmethod
    def upsert(self, stream: Stream, records: Sequence[dict[str, Any]]) -> int: ...

    @abstractmethod
    def close(self) -> None: ...

    def __enter__(self) -> Destination:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class SqlDestination(Destination):
    """Shared SQL for any DB-API driver; subclasses set dialect details."""

    placeholder: ClassVar[str]
    type_map: ClassVar[dict[str, str]]

    def __init__(self, conn: Any):
        self.conn = conn
        self._lock = threading.Lock()  # one connection shared by worker threads

    def create_table_sql(self, stream: Stream) -> str:
        cols = ", ".join(f"{_q(c.name)} {self.type_map[c.type]}" for c in stream.columns)
        pk = ", ".join(_q(k) for k in stream.primary_key)
        return f"CREATE TABLE IF NOT EXISTS {_q(stream.name)} ({cols}, PRIMARY KEY ({pk}))"

    def upsert_sql(self, stream: Stream) -> str:
        names = [c.name for c in stream.columns]
        cols = ", ".join(_q(n) for n in names)
        values = ", ".join([self.placeholder] * len(names))
        pk = ", ".join(_q(k) for k in stream.primary_key)
        updates = ", ".join(f"{_q(n)} = excluded.{_q(n)}" for n in names if n not in stream.primary_key)
        return (
            f"INSERT INTO {_q(stream.name)} ({cols}) VALUES ({values}) "
            f"ON CONFLICT ({pk}) DO UPDATE SET {updates}"
        )

    def ensure_table(self, stream: Stream) -> None:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(self.create_table_sql(stream))
            self.conn.commit()

    def upsert(self, stream: Stream, records: Sequence[dict[str, Any]]) -> int:
        if not records:
            return 0
        names = [c.name for c in stream.columns]
        rows = [tuple(r.get(n) for n in names) for r in records]
        with self._lock:
            cur = self.conn.cursor()
            try:
                cur.executemany(self.upsert_sql(stream), rows)
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return len(rows)

    def close(self) -> None:
        self.conn.close()


class SQLiteDestination(SqlDestination):
    placeholder = "?"
    type_map = {"text": "TEXT", "integer": "INTEGER", "boolean": "INTEGER", "timestamp": "TEXT"}

    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        super().__init__(sqlite3.connect(path, check_same_thread=False))


class PostgresDestination(SqlDestination):
    placeholder = "%s"
    type_map = {"text": "TEXT", "integer": "BIGINT", "boolean": "BOOLEAN", "timestamp": "TIMESTAMPTZ"}

    def __init__(self, dsn: str):
        try:
            import psycopg
        except ImportError as exc:  # optional dependency
            raise RuntimeError("Postgres needs psycopg: pip install 'psycopg[binary]'") from exc
        super().__init__(psycopg.connect(dsn))


def destination_from_url(url: str) -> Destination:
    """sqlite:///path/to/file.db  or  postgresql://user:pass@host/db"""
    if url.startswith("sqlite:///"):
        return SQLiteDestination(url.removeprefix("sqlite:///"))
    if url.startswith(("postgresql://", "postgres://")):
        return PostgresDestination(url)
    raise ValueError(f"unsupported destination {url!r}; use sqlite:///file.db or postgresql://...")


def _q(identifier: str) -> str:
    """Quote an identifier. Names come from our own schema, never from users."""
    return '"' + identifier.replace('"', '""') + '"'
