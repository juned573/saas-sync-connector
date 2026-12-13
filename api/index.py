"""Vercel entry point: every request is routed here by vercel.json."""
import sys
from pathlib import Path

# Make the project root importable regardless of the function's working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saas_sync.web import app  # noqa: E402

__all__ = ["app"]
