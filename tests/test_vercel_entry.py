import importlib.util
import inspect
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

ENTRY = Path(__file__).resolve().parent.parent / "api" / "index.py"


@pytest.fixture(scope="module")
def entry():
    spec = importlib.util.spec_from_file_location("vercel_entry", ENTRY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_vercel_detects_it_as_asgi(entry):
    # Vercel's Python runtime treats `app` as ASGI when its __call__ is a coroutine function.
    assert inspect.iscoroutinefunction(entry.app.__call__)


@pytest.mark.parametrize("prefix", ["", "/api/index", "/api/index.py"])
def test_routes_work_with_or_without_function_prefix(entry, prefix):
    client = TestClient(entry.app)
    assert client.get(f"{prefix}/api/health").json()["status"] == "ok"
    assert "Run live sync" in client.get(prefix or "/").text


def test_mismatched_root_path_is_ignored(entry):
    client = TestClient(entry.app, root_path="/somewhere/else")
    assert client.get("/api/health").status_code == 200


def test_unknown_path_reports_what_app_received(entry):
    res = TestClient(entry.app).get("/api/index/nope")
    assert res.status_code == 404
    assert res.json()["path"] == "/nope"
