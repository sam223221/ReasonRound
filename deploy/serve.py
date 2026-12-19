"""Production entrypoint: the API and the built frontend from one process.

In development Vite serves the frontend on :5173 and proxies /api to uvicorn on
:8000 (see frontend/vite.config.ts). The image has no Vite, so this wrapper serves
the built assets and falls back to index.html for client-side routes such as
/teach/lessons. Routes are registered after the API's, so /api always wins.
"""

import os
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

from backend.app import app

DIST = Path(os.environ.get("LEAGUE_FRONTEND_DIST", Path(__file__).resolve().parent / "frontend_dist")).resolve()


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found.")
    file = (DIST / path).resolve()
    if path and file.is_file() and file.is_relative_to(DIST):
        return FileResponse(file)
    return FileResponse(DIST / "index.html")
