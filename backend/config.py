"""Settings read from the environment once, at import."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DB_PATH = Path(os.environ.get("LEAGUE_DB", ROOT / "data" / "aita.sqlite3"))

# Cookies are Secure only behind HTTPS; local development runs on plain HTTP.
COOKIE_SECURE = os.environ.get("LEAGUE_COOKIE_SECURE", "0") == "1"

# Teacher login is disabled until a password is configured.
TEACHER_PASSWORD = os.environ.get("LEAGUE_TEACHER_PASSWORD", "")

# Where the app is reached; the join link on the projector is built from it.
PUBLIC_URL = os.environ.get("LEAGUE_PUBLIC_URL", "http://127.0.0.1:5173").rstrip("/")

# Aggregates over fewer students than this aren't shown, so no one can be singled out.
MIN_GROUP = int(os.environ.get("LEAGUE_MIN_GROUP", "3"))

RUNNER = os.environ.get("LEAGUE_RUNNER", "auto")  # auto | docker | local; auto prefers docker
# `local` runs student code as the server's own user, without a sandbox. It is refused unless this is 1.
ALLOW_UNSANDBOXED = os.environ.get("LEAGUE_ALLOW_UNSANDBOXED", "0") == "1"
# C# runs at once; more wait (up to runner.SLOT_WAIT seconds) and are then refused as busy.
RUNNER_SLOTS = max(1, int(os.environ.get("LEAGUE_RUNNER_SLOTS") or max(3, os.cpu_count() or 3)))
DOTNET_IMAGE = os.environ.get("LEAGUE_DOTNET_IMAGE", "mcr.microsoft.com/dotnet/sdk:10.0")

UCLOUD_INFERENCE_TOK = os.environ.get("UCLOUD_INFERENCE_TOK", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# offline | ucloud | openrouter | claude | local. With no choice made: UCloud when its token is set,
# else OpenRouter when its key is, else offline.
AI_PROVIDER = os.environ.get("AI_PROVIDER") or (
    "ucloud" if UCLOUD_INFERENCE_TOK else "openrouter" if OPENROUTER_API_KEY else "offline"
)
AI_MODEL = os.environ.get("AI_MODEL", "")
OPENROUTER_MODEL = "anthropic/claude-haiku-5.5"
OPENROUTER_URL = os.environ.get("OPENROUTER_URL", "https://openrouter.ai/api/v1")
AI_LOCAL_URL = os.environ.get("AI_LOCAL_URL", "http://127.0.0.1:8001/v1")
# SDU UCloud's inference service, OpenAI-compatible. The fastest model there, with reasoning off:
# the calls are short and must come back within seconds. GLM-5.3-Flash can't turn reasoning off
# (its least is "low") and was far slower.
UCLOUD_URL = os.environ.get("UCLOUD_URL", "https://ai.cloud.sdu.dk/v1")
UCLOUD_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
UCLOUD_REASONING_EFFORT = os.environ.get("UCLOUD_REASONING_EFFORT", "none")
