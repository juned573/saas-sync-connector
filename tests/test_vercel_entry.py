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


@pytest.mark.parametrize("encoded", ["api/health", "api%2Fhealth"])
def test_original_path_restored_from_rewrite_param(entry, encoded):
    # What Vercel sends after the rewrite: the function path plus ?__path=<original>
    client = TestClient(entry.app)
    res = client.get(f"/api/index?__path={encoded}")
    assert res.json()["status"] == "ok"


def test_rewrite_param_for_home_page(entry):
    assert "Run live sync" in TestClient(entry.app).get("/api/index?__path=").text


def test_rewrite_param_works_for_post_and_keeps_other_query(entry):
    res = TestClient(entry.app).post("/api/index?__path=api/sync&x=1", json={"repos": []})
    assert res.status_code == 422  # reached the sync endpoint's validation


def test_mismatched_root_path_is_ignored(entry):
    client = TestClient(entry.app, root_path="/somewhere/else")
    assert client.get("/api/health").status_code == 200


def test_unknown_path_reports_what_app_received(entry):
    res = TestClient(entry.app).get("/api/index/nope")
    assert res.status_code == 404
    assert res.json()["path"] == "/nope"
