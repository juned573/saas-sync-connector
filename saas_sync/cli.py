"""Command line interface.

    python -m saas_sync check
    python -m saas_sync sync --repos pallets/click --dest sqlite:///github.db
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date

from . import github
from .auth import auth_from_env
from .client import ApiError
from .destinations import destination_from_url
from .engine import SyncEngine
from .state import StateStore


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _start_date(value: str) -> str:
    try:
        return date.fromisoformat(value).strftime("%Y-%m-%dT00:00:00Z")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="saas_sync", description="Sync GitHub data into SQLite or Postgres.")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="test the connection and show the rate limit")

    sync = sub.add_parser("sync", help="run a sync")
    sync.add_argument("--repos", type=_csv, required=True, help="comma-separated owner/name list")
    sync.add_argument("--streams", type=_csv, default=list(github.STREAMS),
                      help=f"comma-separated, default all: {','.join(github.STREAMS)}")
    sync.add_argument("--dest", default="sqlite:///github.db", help="sqlite:///file.db or postgresql://...")
    sync.add_argument("--state", default="state.json", help="where to keep incremental cursors")
    sync.add_argument("--start-date", type=_start_date, help="ignore data older than YYYY-MM-DD")
    sync.add_argument("--workers", type=int, default=4, help="concurrent streams (default 4)")
    sync.add_argument("--full-refresh", action="store_true", help="ignore saved cursors")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(threadName)-10s %(message)s",
        datefmt="%H:%M:%S",
    )
    client = github.make_client(auth_from_env(os.environ))

    if args.command == "check":
        try:
            info = github.check_connection(client)
        except ApiError as exc:
            print(f"Connection failed: {exc}", file=sys.stderr)
            return 1
        print(f"Connected with {info['auth']}: {info['remaining']}/{info['limit']} requests left, "
              f"resets at {info['resets_at']}")
        return 0

    try:
        streams = github.build_streams(args.repos, args.streams)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    with destination_from_url(args.dest) as dest:
        engine = SyncEngine(client, dest, StateStore(args.state), workers=args.workers,
                            start_date=args.start_date, full_refresh=args.full_refresh)
        results = engine.run(streams)

    print()
    print(f"{'stream':<40} {'status':<7} {'records':>8} {'secs':>6}  cursor")
    for r in results:
        print(f"{r.state_key:<40} {'ok' if r.ok else 'FAILED':<7} {r.records:>8} {r.seconds:>6}  {r.cursor or '-'}")
        if r.error:
            print(f"    {r.error}")
    print(f"\n{client.request_count} API requests, rate limit remaining: {client.last_rate_limit_remaining}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
