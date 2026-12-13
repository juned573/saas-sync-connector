"""Live demo: a web page that runs a real sync and shows incremental re-sync.

Each request syncs into a throwaway SQLite file, runs the same sync a second
time to show that only new data is fetched, and returns both runs plus sample
rows. Run locally with:  uvicorn saas_sync.web:app --reload
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import __version__, github
from .auth import auth_from_env
from .client import ApiError, RetryPolicy
from .destinations import SQLiteDestination
from .engine import StreamResult, SyncEngine
from .state import StateStore
from .web_page import PAGE

MAX_RECORDS_PER_STREAM = 300  # keeps a demo request fast and quota-friendly
MAX_CONCURRENT_SYNCS = 2
SAMPLE_ROWS = 5
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
SAMPLE_ORDER = {"issues": "updated_at", "pull_requests": "updated_at", "commits": "committed_at"}

app = FastAPI(title="saas-sync live demo", version=__version__)
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_SYNCS)


class SyncRequest(BaseModel):
    repos: list[str] = Field(min_length=1, max_length=3)
    streams: list[str] = Field(default_factory=lambda: list(github.STREAMS), min_length=1)
    days: int = Field(default=30, ge=1, le=90)

    @field_validator("repos")
    @classmethod
    def _valid_repos(cls, repos: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(r.strip() for r in repos if r.strip()))
        bad = [r for r in cleaned if not REPO_RE.match(r)]
        if bad or not cleaned:
            raise ValueError(f"repos must look like owner/name, got {bad or repos}")
        return cleaned

    @field_validator("streams")
    @classmethod
    def _valid_streams(cls, streams: list[str]) -> list[str]:
        unknown = [s for s in streams if s not in github.STREAMS]
        if unknown:
            raise ValueError(f"unknown stream(s) {unknown}; choose from {sorted(github.STREAMS)}")
        return list(dict.fromkeys(streams))


def _client():
    # Fail fast on a public demo: never hold a request open for a long rate-limit wait.
    return github.make_client(
        auth_from_env(os.environ),
        retry=RetryPolicy(max_retries=2, base_delay=0.5, max_delay=4, max_rate_limit_wait=5),
        timeout=15,
    )


def _result_json(r: StreamResult) -> dict[str, Any]:
    return {"stream": r.stream, "key": r.state_key, "records": r.records, "seconds": r.seconds,
            "cursor": r.cursor, "error": r.error, "truncated": r.truncated}


def _samples(db_path: str, streams: list[str]) -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    try:
        out = {}
        for name in streams:
            order = SAMPLE_ORDER.get(name)
            sql = f'SELECT * FROM "{name}"' + (f' ORDER BY "{order}" DESC' if order else "") + f" LIMIT {SAMPLE_ROWS}"
            cur = conn.execute(sql)
            total = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            out[name] = {"columns": [d[0] for d in cur.description], "rows": cur.fetchall(), "total": total}
        return out
    finally:
        conn.close()


@app.exception_handler(404)
async def not_found(request: Request, exc: Exception) -> JSONResponse:
    # Report the path the app actually received: makes hosting/routing issues obvious.
    return JSONResponse(
        {"detail": getattr(exc, "detail", "Not Found"), "path": request.url.path,
         "root_path": request.scope.get("root_path", "")},
        status_code=404,
    )


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return PAGE


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/check")
def check() -> dict[str, Any]:
    try:
        return github.check_connection(_client())
    except ApiError as exc:
        raise HTTPException(502, f"GitHub connection failed: {exc}") from exc


@app.post("/api/sync")
def sync(req: SyncRequest) -> dict[str, Any]:
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "Busy running other syncs, try again in a few seconds.")
    workdir = tempfile.mkdtemp(prefix="saas-sync-")
    try:
        db_path = os.path.join(workdir, "demo.db")
        state = StateStore(os.path.join(workdir, "state.json"))
        start = (datetime.now(timezone.utc) - timedelta(days=req.days)).strftime("%Y-%m-%dT00:00:00Z")
        streams = github.build_streams(req.repos, req.streams)
        client = _client()
        runs = []
        with SQLiteDestination(db_path) as dest:
            for label in ("first", "second"):
                engine = SyncEngine(client, dest, state, workers=4, start_date=start,
                                    max_records=MAX_RECORDS_PER_STREAM)
                before = client.request_count
                results = engine.run(streams)
                runs.append({"label": label, "api_requests": client.request_count - before,
                             "results": [_result_json(r) for r in results]})
        return {
            "auth": client.auth.name,
            "start_date": start,
            "max_records_per_stream": MAX_RECORDS_PER_STREAM,
            "rate_limit_remaining": client.last_rate_limit_remaining,
            "runs": runs,
            "state": state.snapshot(),
            "samples": _samples(db_path, req.streams),
        }
    finally:
        _slots.release()
        shutil.rmtree(workdir, ignore_errors=True)
