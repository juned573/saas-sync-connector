"""Vercel entry point: every request is routed here by vercel.json."""
import re
import sys
from pathlib import Path

# Make the project root importable regardless of the function's working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saas_sync.web import app as fastapi_app  # noqa: E402

_FUNCTION_PREFIX = re.compile(r"^/api/index(\.py)?(?=/|$)")


class VercelPathFix:
    """Hand FastAPI the path the visitor asked for.

    Behind the vercel.json rewrite, a request can reach the function with the
    function's own path (/api/index) as a prefix, or with a root_path that no
    longer matches. Either makes every route 404, so strip both here.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope)
            path = _FUNCTION_PREFIX.sub("", scope.get("path") or "/") or "/"
            scope["path"] = path
            scope["raw_path"] = path.encode()
            scope["root_path"] = ""
        await self.inner(scope, receive, send)


app = VercelPathFix(fastapi_app)

__all__ = ["app"]
