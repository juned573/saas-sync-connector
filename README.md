# saas-sync: a GitHub → SQLite/Postgres data connector

**[Live demo](https://saas-sync-connector.vercel.app/)**: run a real sync in your browser.

A small ELT connector that pulls data from a SaaS REST API (GitHub) and loads it
into a relational database. It's built the way a production connector has to be:
it handles auth, pagination, rate limits, retries, incremental sync, idempotent
loads and concurrent extraction.

```
GitHub REST API ──► ApiClient ──► Streams ──► SyncEngine ──► Destination
 (auth, pages,     (retries,     (schema +    (threads,      (SQLite /
  rate limits)      backoff)      transform)   batches,       Postgres
                                               cursors)       upserts)
```

## Features

| Concern | How it's handled |
|---|---|
| **Authentication** | Pluggable strategies: Bearer token, HTTP Basic, or anonymous ([`auth.py`](saas_sync/auth.py)). Secrets never appear in logs or `repr`. |
| **Pagination** | Follows the `Link: <...>; rel="next"` header until the last page. |
| **Rate limits** | On 403/429 it reads `X-RateLimit-Remaining`/`X-RateLimit-Reset` and `Retry-After`, sleeps until the reset, and refuses waits longer than 15 min. A plain 403 (permissions) fails fast instead. |
| **Retries** | Exponential backoff with jitter for 5xx, 429 and network errors. 401/404 fail immediately with typed errors. |
| **Incremental sync** | Each stream saves a cursor (`updated_at` / `committed_at`) in `state.json`. Three strategies: **full refresh** (repositories), **server-side `since` filter** (issues, commits) and **client-side stop-at-cursor** (pull requests, whose API has no `since`). |
| **Safe checkpoints** | Cursors only advance after every record is written, and state files are written atomically (temp file + rename). |
| **Idempotent loads** | `INSERT ... ON CONFLICT DO UPDATE` upserts on each stream's primary key (composite for commits), so re-runs never duplicate rows. |
| **Concurrency** | Streams run in parallel on a thread pool (I/O-bound work). A failing stream is reported and doesn't stop the others. |
| **Schema** | Each stream declares typed columns; tables are created from them, with types mapped per database. |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev,postgres]"

# optional: 5,000 requests/hour instead of 60
export GITHUB_TOKEN=ghp_...            # Bearer auth
export GITHUB_USERNAME=you             # add this too for Basic auth

python -m saas_sync check
python -m saas_sync sync --repos pallets/click,psf/requests --start-date 2026-10-01 \
    --dest sqlite:///demo/github.db --state demo/state.json
```

Other options: `--streams issues,commits`, `--workers 8`, `--full-refresh`,
`--dest postgresql://user:pass@localhost:5432/db`.

## Sample run (two live repos, anonymous auth)

First run, from 2026-10-01: 8 streams in parallel, **279 records in about 3 seconds**, 9 API calls.

```
stream                                   status   records   secs  cursor
pallets/click:issues                     ok            46   1.91  2026-12-12T16:30:15Z
pallets/click:pull_requests              ok            76   2.23  2026-12-10T14:34:08Z
pallets/click:commits                    ok            61   0.73  2026-12-10T00:37:21Z
psf/requests:issues                      ok            44   1.06  2026-12-13T00:05:11Z
psf/requests:pull_requests               ok            48   1.72  2026-12-13T00:05:17Z
...
```

Second run: each stream fetches only records at or after its saved cursor
(1 per stream), and the upserts leave the table row counts unchanged.

## Live demo

**Live demo:** https://saas-sync-connector.vercel.app/

The web demo ([`web.py`](saas_sync/web.py)) lets anyone enter up to 3 public
repos and runs a real sync into a temporary SQLite database. It then runs the
same sync **again**, so you can see the incremental re-sync fetch only what
changed (183 records on run 1 → 8 on run 2 for the default repos). It also
shows the loaded rows and the saved `state.json`. Each demo run is capped at 300
records per stream and fails fast on rate limits, so a public page can't hang.

Run it locally:

```bash
pip install -e ".[dev]"
uvicorn saas_sync.web:app --reload        # http://localhost:8000
```

### Deploy to Vercel (free)

1. Push this repo to GitHub.
2. On vercel.com: **Add New → Project → Import** the repo, leave the settings
   as they are, and click **Deploy**. [`vercel.json`](vercel.json) sends every
   request to the FastAPI app in [`api/index.py`](api/index.py), and Vercel
   installs dependencies from `requirements.txt`.
3. Recommended: under **Settings → Environment Variables**, add `GITHUB_TOKEN`,
   then redeploy (**Deployments → ⋯ → Redeploy**). Use a fine-grained token
   with **public repositories, read-only** access and no extra permissions.
   This raises the limit from 60 to 5,000 requests/hour, and anonymous requests
   from Vercel share an IP with other sites.

Check it: `https://<your-app>.vercel.app/api/health` should return `{"status":"ok"}`.

### Other hosts

- **Render:** New → Blueprint, pick the repo; [`render.yaml`](render.yaml)
  configures everything. The free plan sleeps after 15 minutes idle.
- **Railway:** reads the [`Procfile`](Procfile).

API endpoints: `GET /api/health`, `GET /api/check`, `POST /api/sync`
with `{"repos": ["owner/name"], "streams": ["issues"], "days": 30}`.

## Tests

```bash
pytest -v
```

The 78 tests mock HTTP with `responses`, so they run offline in under a second.
They cover auth headers, backoff timing, rate-limit waits, 401/403/404/409
handling, pagination, every stream's transform and incremental logic, upsert
idempotency, failure isolation, record caps, the CLI and the web API. The Postgres test runs when
`POSTGRES_URL` is set. GitHub Actions ([ci.yml](.github/workflows/ci.yml)) runs
the full suite against a real Postgres 16 service on Python 3.11 to 3.13.

## Layout

```
saas_sync/
  auth.py          auth strategies
  client.py        HTTP client: retries, rate limits, pagination
  streams.py       Stream base class + schema types
  github.py        GitHub source: 4 streams
  destinations.py  SQLite / Postgres upsert destinations
  state.py         cursor persistence
  engine.py        concurrent sync engine
  cli.py           `check` and `sync` commands
  web.py           FastAPI live demo (+ web_page.py, the page itself)
api/index.py       Vercel entry point (vercel.json routes all requests here)
tests/
```

## Adding a new source

Subclass `Stream`, declare `name`, `primary_key`, `columns` and optionally
`cursor_field`, then implement `read(client, cursor)` to yield flat dicts. The
engine, destinations and state handling work unchanged.
