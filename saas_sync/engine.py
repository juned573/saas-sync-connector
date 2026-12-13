"""Sync engine: runs streams concurrently, loads in batches, saves cursors."""
from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .client import ApiClient
from .destinations import Destination
from .state import StateStore
from .streams import Stream

log = logging.getLogger(__name__)


@dataclass
class StreamResult:
    stream: str
    state_key: str
    records: int = 0
    cursor: str | None = None
    seconds: float = 0.0
    error: str | None = None
    truncated: bool = False  # stopped at max_records; cursor not advanced

    @property
    def ok(self) -> bool:
        return self.error is None


class SyncEngine:
    def __init__(
        self,
        client: ApiClient,
        destination: Destination,
        state: StateStore,
        *,
        workers: int = 4,
        batch_size: int = 500,
        start_date: str | None = None,
        full_refresh: bool = False,
        max_records: int | None = None,
    ):
        if workers < 1 or batch_size < 1:
            raise ValueError("workers and batch_size must be >= 1")
        if max_records is not None and max_records < 1:
            raise ValueError("max_records must be >= 1")
        self.max_records = max_records
        self.client = client
        self.destination = destination
        self.state = state
        self.workers = workers
        self.batch_size = batch_size
        self.start_date = start_date
        self.full_refresh = full_refresh

    def run(self, streams: Sequence[Stream]) -> list[StreamResult]:
        tables_done: set[str] = set()
        for stream in streams:  # create tables up front, once per table
            if stream.name not in tables_done:
                self.destination.ensure_table(stream)
                tables_done.add(stream.name)

        # I/O-bound work (HTTP waits), so threads give real parallelism here.
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="sync") as pool:
            return list(pool.map(self._run_one, streams))

    def _run_one(self, stream: Stream) -> StreamResult:
        """Never raises: one failing stream must not stop the others."""
        result = StreamResult(stream=stream.name, state_key=stream.state_key)
        started = time.monotonic()
        try:
            self._sync(stream, result)
            log.info("[%s] done: %d records, cursor=%s", stream.state_key, result.records, result.cursor)
        except Exception as exc:  # noqa: BLE001 - reported in the summary
            result.error = f"{type(exc).__name__}: {exc}"
            log.error("[%s] failed: %s", stream.state_key, result.error)
        result.seconds = round(time.monotonic() - started, 2)
        return result

    def starting_cursor(self, stream: Stream) -> str | None:
        if not stream.incremental:
            return None
        saved = None if self.full_refresh else self.state.get(stream.state_key)
        candidates = [c for c in (saved, self.start_date) if c]
        return max(candidates) if candidates else None

    def _sync(self, stream: Stream, result: StreamResult) -> None:
        cursor = self.starting_cursor(stream)
        log.info("[%s] starting (%s, cursor=%s)", stream.state_key,
                 "incremental" if stream.incremental else "full refresh", cursor)
        max_cursor = cursor
        batch: list[dict] = []
        seen = 0
        for record in stream.read(self.client, cursor):
            if self.max_records is not None and seen >= self.max_records:
                result.truncated = True
                break
            seen += 1
            batch.append(record)
            if stream.cursor_field:
                value = record.get(stream.cursor_field)
                if value and (max_cursor is None or value > max_cursor):
                    max_cursor = value
            if len(batch) >= self.batch_size:
                result.records += self.destination.upsert(stream, batch)
                batch = []
        result.records += self.destination.upsert(stream, batch)

        # Only advance the cursor after every record is safely written. Some
        # streams read newest-first, so saving it mid-stream could skip data
        # if the run crashed halfway.
        # A truncated read may have skipped records older than max_cursor
        # (newest-first streams), so its cursor must not be saved.
        if stream.incremental and max_cursor and not result.truncated:
            self.state.set(stream.state_key, max_cursor)
        result.cursor = max_cursor
