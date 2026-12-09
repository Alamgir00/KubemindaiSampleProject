"""PostgreSQL-backed API integration tests.

Run with DATABASE_URL pointing to a disposable test database:
    DATABASE_URL=postgresql://... pytest -v test/test_postgres_integration.py
"""
import importlib.util
import json
import os
import pathlib
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import psycopg2
import pytest

DATABASE_URL = os.environ.get("DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="DATABASE_URL is required for PostgreSQL integration tests",
)

APP_PATH = pathlib.Path(__file__).resolve().parents[1] / "devops-task-board" / "app.py"

# Reuse the application module loaded by test/test_app.py when the complete
# test suite is collected. Importing it twice would register Prometheus metrics
# twice in the default registry and raise a duplicate-timeseries exception.
APP = sys.modules.get("app_module")
if APP is None:
    SPEC = importlib.util.spec_from_file_location("app_module", APP_PATH)
    APP = importlib.util.module_from_spec(SPEC)
    sys.modules["app_module"] = APP
    SPEC.loader.exec_module(APP)

APP.DATABASE_URL = DATABASE_URL


@pytest.fixture(scope="module")
def api():
    APP.initialize_database_with_retry()
    server = ThreadingHTTPServer(("127.0.0.1", 0), APP.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def clean_database():
    if not DATABASE_URL:
        yield
        return
    with psycopg2.connect(DATABASE_URL) as connection:
        with connection.cursor() as cursor:
            cursor.execute("TRUNCATE TABLE tasks RESTART IDENTITY")
    yield


def request(api, path, method="GET", payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        api + path,
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method=method,
    )
    try:
        response = urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, json.loads(response.read().decode())


def test_database_ready(api):
    status, body = request(api, "/readyz")
    assert status == 200
    assert body["status"] == "ready"


def test_task_crud_is_persisted_in_postgres(api):
    status, created = request(
        api, "/api/tasks", "POST", {"title": "PostgreSQL integration task"}
    )
    assert status == 201
    task_id = created["id"]

    status, tasks = request(api, "/api/tasks")
    assert status == 200
    assert any(task["id"] == task_id for task in tasks["tasks"])

    status, updated = request(
        api, f"/api/tasks/{task_id}", "PATCH", {"done": True}
    )
    assert status == 200
    assert updated["done"] is True

    with psycopg2.connect(DATABASE_URL) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT title, done FROM tasks WHERE id = %s", (task_id,)
            )
            row = cursor.fetchone()
    assert row == ("PostgreSQL integration task", True)

    status, deleted = request(api, f"/api/tasks/{task_id}", "DELETE")
    assert status == 200
    assert deleted["deleted"] == task_id


def test_missing_task_returns_404_from_postgres(api):
    status, body = request(
        api, "/api/tasks/999999", "PATCH", {"done": True}
    )
    assert status == 404
    assert body["error"] == "Task not found"
