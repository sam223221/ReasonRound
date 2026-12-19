# syntax=docker/dockerfile:1

# ---- build the frontend ---------------------------------------------------
FROM node:22-alpine AS frontend
WORKDIR /src/frontend
# Lockfiles first, so npm ci stays cached until dependencies actually change.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- runtime --------------------------------------------------------------
FROM python:3.13-slim AS runtime
WORKDIR /app

# The .NET SDK inside the image, so student C# compiles and runs without Docker-in-Docker.
# Globalization-invariant mode avoids needing ICU in the slim base image.
COPY --from=mcr.microsoft.com/dotnet/sdk:10.0 /usr/share/dotnet /usr/share/dotnet
RUN ln -s /usr/share/dotnet/dotnet /usr/local/bin/dotnet
ENV DOTNET_ROOT=/usr/share/dotnet \
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1

# LibreOffice turns an uploaded PowerPoint file into a PDF (backend/slides.py runs `soffice --headless
# --convert-to pdf`). Without it only PDF uploads work. Impress alone and a few fonts, no recommended
# packages, and the apt lists removed in the same layer so they don't stay in the image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-impress fonts-dejavu fonts-liberation \
 && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt

COPY backend/ ./backend/
COPY scripts/__init__.py scripts/simulate_class.py ./scripts/
COPY deploy/serve.py ./serve.py
COPY --from=frontend /src/frontend/dist ./frontend_dist

# SQLite lives on a volume. The app creates the file on first boot, so the
# directory has to be writable by the unprivileged user that runs the server, and by nobody else.
RUN groupadd --system --gid 1001 aita \
 && useradd --system --uid 1001 --gid aita aita \
 && mkdir -p /data && chown aita:aita /data && chmod 700 /data
USER aita

# Student C# runs in this container as the server's own user: the `local` runner is NOT a sandbox
# (it can read /data and the environment). It is good for a demo; for real students run the app on
# the host with LEAGUE_RUNNER=docker instead (README, "Deployment").
# HOME=/tmp: the aita user has no home folder, and LibreOffice's dconf and fontconfig warn without a writable one.
ENV LEAGUE_DB=/data/aita.sqlite3 \
    LEAGUE_FRONTEND_DIST=/app/frontend_dist \
    LEAGUE_RUNNER=local \
    LEAGUE_ALLOW_UNSANDBOXED=1 \
    FORWARDED_ALLOW_IPS=127.0.0.1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

EXPOSE 8000
# Behind a reverse proxy, trust its X-Forwarded-For so the login limiter counts real clients, not the
# proxy. FORWARDED_ALLOW_IPS is the address the proxy's connections arrive FROM, as seen inside this
# container. A proxy on the Docker host does not arrive from 127.0.0.1 but from the Docker bridge
# gateway (e.g. 172.18.0.1; see `docker network inspect`), so set that. `*` is acceptable only when the
# port is not published beyond the host (compose binds it to 127.0.0.1). The default trusts nobody.
#
# --ws-max-size 1 MiB: the live drawing's messages are far smaller (the server drops one over 256 000
# characters), so a client can't make it read 16 MiB frames, uvicorn's default.
CMD ["sh", "-c", "exec uvicorn serve:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --ws-max-size 1048576"]
