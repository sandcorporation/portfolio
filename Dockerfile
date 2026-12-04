# One image: the Vite build is baked in and collected into Django's static files (served by whitenoise).
# Built as linux/arm64 by GitHub Actions (image.yml, ubuntu-24.04-arm); Jenkins deployment only pulls published images. Also builds on x86 for local checks.

FROM node:24-alpine@sha256:da569d43a16b0fb87cfd57abdbf55e8bf7175a19683ebca4328bbddb68061a4c AS frontend
RUN npm install -g pnpm@11.25.0
WORKDIR /app/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
# Renderer tests import the shared example document; `tsc` in the build type-checks them too.
COPY fixtures/ /app/fixtures/
RUN pnpm build

# Python deps. mysqlclient has no Linux wheels, so it compiles here against the MariaDB
# Connector/C headers (`default-libmysqlclient-dev`); the runtime only needs the shared library.
FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS pydeps
# git + openssh-client: sandcorp-authkit is a private git dependency fetched over ssh; sandcorp-kit is
# public and a plain https git dependency (no rewrite needed).
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev git openssh-client \
 && rm -rf /var/lib/apt/lists/*
# The deploy key never enters the image: BuildKit forwards the agent (`--mount=type=ssh`) for the
# one RUN below. known_hosts lives in this build stage only; the runtime stage copies /opt/venv.
RUN mkdir -p -m 0700 /root/.ssh && ssh-keyscan github.com >> /root/.ssh/known_hosts
COPY --from=ghcr.io/astral-sh/uv:0.12.9@sha256:8b940d3a9d65bed080436972241af2e21c84b5e8c9193f7014ed71479ee795ff /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
# AUTHKIT_VIA_HTTPS=1 (GitHub Actions image.yml): sandcorp-auth is public, so fetch it over https with no key. Not a secret.
# Empty (local builds): fetch over the forwarded ssh agent as before.
ARG AUTHKIT_VIA_HTTPS=
RUN --mount=type=ssh if [ -n "$AUTHKIT_VIA_HTTPS" ]; then \
      git config --global url."https://github.com/".insteadOf "ssh://git@github.com/"; \
    fi \
 && uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS runtime
# libmariadb3: the client library mysqlclient links to.
# GUNICORN_CMD_ARGS: gunicorn >= 26.2 opens a control socket under $HOME by default; `app` has no
# home directory (--no-create-home), so every start logged `Control server error: [Errno 13]`.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libmariadb3 \
 && rm -rf /var/lib/apt/lists/*
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    GUNICORN_CMD_ARGS="--no-control-socket"
WORKDIR /app/backend
COPY --from=pydeps /opt/venv /opt/venv
COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
RUN DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput \
 && useradd --uid 1000 --no-create-home app \
 && install -d -o app -g app -m 0750 /var/lib/portfolio/purge
USER app
EXPOSE 8000
CMD ["sh", "-c", "exec env DB_READ_TIMEOUT=${WEB_DB_READ_TIMEOUT:-5} gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${GUNICORN_WORKERS:-2} --timeout 30 --access-logfile -"]
