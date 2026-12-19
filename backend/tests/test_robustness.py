"""A slow AI or a burst of runs must not freeze the room, and student code must not run unsandboxed by accident."""

import os
import shutil
import sys
import threading
import time
import types

import pytest

from backend import ai, config, feedback, lessons, moderation, runner, summary
from backend.tests.test_tasks import at


# ---- AI timeouts -------------------------------------------------------------------


@pytest.fixture()
def recorded(monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda system, user, max_tokens=600, timeout=ai.TIMEOUT: calls.append(timeout) or "{}")
    return calls


def test_moderation_waits_five_seconds_feedback_fifteen_and_summaries_thirty(recorded, teacher, session):
    from backend import db

    with db.transaction() as conn:
        moderation.flagged(conn, "a long enough answer about interfaces and classes", "task")
    assert recorded[-1] == ai.TIMEOUT_MODERATION == 5
    feedback.open_feedback(lessons.BUILTIN["tasks"]["open"][0], "an answer")
    assert recorded[-1] == ai.TIMEOUT == 15
    with db.transaction() as conn:
        s = conn.execute("SELECT * FROM lecture_sessions").fetchone()
        summary.note(conn, dict(s))
    assert recorded[-1] == ai.TIMEOUT_LONG == 30


def test_openrouter_passes_the_timeout_to_httpx(monkeypatch):
    import httpx

    monkeypatch.setattr(config, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test")
    seen = {}

    def post(url, json, headers, timeout):
        seen["timeout"] = timeout
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(ai.httpx, "post", post)
    ai.complete("s", "u", 50, timeout=5)
    assert seen["timeout"] == 5
    ai.complete("s", "u")
    assert seen["timeout"] == ai.TIMEOUT


def test_claude_uses_haiku_no_retries_the_timeout_and_the_callers_max_tokens(monkeypatch):
    seen = {}

    class Messages:
        def create(self, **kw):
            seen["create"] = kw
            return types.SimpleNamespace(
                stop_reason="end_turn", model=kw["model"], content=[types.SimpleNamespace(type="text", text="fine")]
            )

    class Client:
        def __init__(self, **kw):
            seen["client"] = kw
            self.messages = Messages()

    import anthropic

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    monkeypatch.setattr(config, "AI_PROVIDER", "claude")
    monkeypatch.setattr(config, "AI_MODEL", "")
    assert ai.complete("s", "u", 60, timeout=5) == "fine"
    assert seen["client"] == {"timeout": 5, "max_retries": 0}
    assert seen["create"]["model"] == "claude-haiku-5-5"
    assert seen["create"]["max_tokens"] == 60
    assert seen["create"]["thinking"] == {"type": "disabled"}


# ---- the runner ----------------------------------------------------------------------


@pytest.fixture()
def fresh_backend(monkeypatch):
    monkeypatch.setattr(runner, "_cached", None)
    monkeypatch.setattr(runner, "_local_dotnet", lambda: "/usr/share/dotnet")
    return monkeypatch


def test_auto_prefers_docker_then_local_only_when_allowed(fresh_backend):
    m = fresh_backend
    m.setattr(config, "RUNNER", "auto")
    m.setattr(config, "ALLOW_UNSANDBOXED", True)
    m.setattr(runner, "_docker", lambda: True)
    assert runner._detect() == "docker"
    m.setattr(runner, "_docker", lambda: False)
    assert runner._detect() == "local"
    m.setattr(config, "ALLOW_UNSANDBOXED", False)
    assert runner._detect() is None


def test_local_refuses_without_the_opt_in(fresh_backend):
    fresh_backend.setattr(config, "RUNNER", "local")
    fresh_backend.setattr(config, "ALLOW_UNSANDBOXED", False)
    with pytest.raises(runner.RunnerUnavailable, match="LEAGUE_ALLOW_UNSANDBOXED=1"):
        runner.run_program("Console.WriteLine(1);")


def test_the_backend_is_remembered_for_a_minute(fresh_backend):
    calls = []
    fresh_backend.setattr(runner, "_detect", lambda: calls.append(1) or "docker")
    assert runner.backend() == runner.backend() == "docker"
    assert len(calls) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="process groups")
def test_a_local_timeout_kills_the_whole_process_group(fresh_backend, tmp_path):
    pidfile = tmp_path / "child.pid"
    fresh_backend.setattr(runner, "SCRIPT", f"sleep 30 & echo $! > {pidfile}; wait")
    fresh_backend.setattr(runner, "LOCAL_TIMEOUT", 1)
    _, killed = runner._run_local({"a.cs": ""}, "@@sep@@")
    assert killed
    pid = int(pidfile.read_text())
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the program's child process survived the timeout")


@pytest.mark.skipif(not (shutil.which("setsid") and shutil.which("timeout")), reason="needs setsid and GNU timeout (Linux; run it in the app image)")
def test_a_child_that_escapes_the_group_and_holds_the_output_cant_hang_the_run(fresh_backend, tmp_path):
    """A student line such as Process.Start("setsid", "sleep 999999") starts a process in its own session:
    the group kill misses it and it keeps the output pipe open. The run must still end, and free its slot."""
    pidfile = tmp_path / "escaped.pid"
    fresh_backend.setattr(runner, "SCRIPT", f"setsid sh -c 'echo $$ > {pidfile}; exec sleep 30' & sleep 30")
    fresh_backend.setattr(runner, "LOCAL_TIMEOUT", 1)
    fresh_backend.setattr(runner, "backend", lambda: "local")
    slots = threading.BoundedSemaphore(1)
    fresh_backend.setattr(runner, "_slots", slots)
    started = time.monotonic()
    try:
        result = runner._execute({"Program.cs": ""})
        took = time.monotonic() - started
        assert took < 8, f"the run took {took:.1f}s"
        assert result["timed_out"] and not result["compiled"]
        assert slots.acquire(blocking=False), "the run kept its slot"
    finally:
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), 9)
            except ProcessLookupError:
                pass


def test_a_run_that_waits_too_long_for_a_slot_is_refused_with_503(teacher, session, join, monkeypatch):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    student = join()
    position = at(student, "no_help")["position"]
    monkeypatch.setattr(runner, "backend", lambda: "local")
    monkeypatch.setattr(runner, "SLOT_WAIT", 0.05)
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(runner, "_slots", slots)
    r = student.post(f"/api/tasks/{position}/run", json={"line": "return 1;"})
    assert r.status_code == 503
    assert r.json()["detail"] == runner.BUSY


def test_the_thread_limit_is_raised_at_startup(app):
    import anyio.to_thread
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
        limit = c.portal.call(lambda: anyio.to_thread.current_default_thread_limiter().total_tokens)
    assert limit == 200
