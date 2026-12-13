"""Vercel entry point: every request is routed here by vercel.json."""
import re
import sys
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode

# Make the project root importable regardless of the function's working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saas_sync.web import app as fastapi_app  # noqa: E402

PATH_PARAM = "__path"
_FUNCTION_PREFIX = re.compile(r"^/api/index(\.py)?(?=/|$)")


class VercelPathFix:
    """Hand FastAPI the path the visitor asked for.

    The vercel.json rewrite sends every request to this function, and the
    runtime then sees /api/index as the path. The rewrite passes the original
    path in the `__path` query parameter, so restore it from there (falling
    back to stripping the function prefix) and drop any stale root_path.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope)
            params = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
            original = [v for k, v in params if k == PATH_PARAM]
            if original:
                path = "/" + unquote(original[0]).lstrip("/")
            else:
                path = _FUNCTION_PREFIX.sub("", scope.get("path") or "/") or "/"
            scope["path"] = path
            scope["raw_path"] = path.encode()
            scope["root_path"] = ""
            scope["query_string"] = urlencode([(k, v) for k, v in params if k != PATH_PARAM]).encode("latin-1")
        await self.inner(scope, receive, send)


app = VercelPathFix(fastapi_app)

__all__ = ["app"]
