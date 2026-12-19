#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# The backend needs Python 3.11 or newer. `python3` is often older (macOS ships 3.9), so look for a newer one first.
python=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    python="$candidate"
    break
  fi
done
if [[ -z "$python" ]]; then
  echo 'Python 3.11 or newer is needed, and none was found (tried python3.14 to python3.11, then python3).'
  echo 'Install one, for example: brew install python@3.13'
  exit 1
fi
echo "Using $($python --version) ($(command -v "$python"))"

"$python" -m venv .venv
.venv/bin/pip install -r backend/requirements.lock.txt
npm --prefix frontend ci
printf '\nReady. Run scripts/dev.sh and open http://127.0.0.1:5173\n'
printf 'For C# code exercises, start Docker and run: docker pull mcr.microsoft.com/dotnet/sdk:10.0\n'
if [[ -z "${LEAGUE_SOFFICE:-}" ]] && ! command -v soffice >/dev/null 2>&1; then
  printf 'For PowerPoint uploads: brew install --cask libreoffice\n'
fi
