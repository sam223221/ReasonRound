"""API server for browser tests (frontend/tests/aita.spec.ts): a throwaway database, port 18901."""

import os
import tempfile

import uvicorn

os.environ["LEAGUE_DB"] = os.path.join(tempfile.mkdtemp(prefix="aita-e2e-"), "test.sqlite3")
os.environ["AI_PROVIDER"] = "offline"
os.environ["LEAGUE_TEACHER_PASSWORD"] = "browser-test-only"

if __name__ == "__main__":
    uvicorn.run("backend.app:app", host="127.0.0.1", port=18901, log_level="warning")
