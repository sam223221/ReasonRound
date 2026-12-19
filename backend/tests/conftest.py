import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LEAGUE_DB", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("AI_PROVIDER", "offline")
    monkeypatch.setenv("LEAGUE_TEACHER_PASSWORD", "teach")
    from backend import config

    importlib.reload(config)
    from backend import app as app_module

    return app_module.app


@pytest.fixture()
def teacher(app):
    c = TestClient(app)
    c.__enter__()
    assert c.post("/api/teacher/login", json={"password": "teach"}).status_code == 200
    return c


@pytest.fixture()
def session(teacher):
    """An open session on the built-in lesson."""
    return teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]


@pytest.fixture()
def join(app, session):
    def _join(code=None):
        c = TestClient(app)
        c.__enter__()
        r = c.post("/api/join", json={"code": code or session["join_code"]})
        assert r.status_code == 200, r.text
        return c
    return _join
