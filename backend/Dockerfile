# syntax=docker/dockerfile:1.7
# One image for the API, the worker and migrations; the command is chosen at run time:
#   API      uvicorn offerkavach.main:app --host 0.0.0.0 --port 8000   (default)
#   worker   python -m offerkavach.worker
#   migrate  alembic upgrade head

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies only, from the lockfile. The app itself is copied as source in the next stage.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim AS runtime
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home app
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY --from=builder --chown=app:app /app/.venv /app/.venv
# .dockerignore keeps tests, caches, .env files and local data out of the image.
COPY --chown=app:app . .

# In AWS the database password comes from the RDS-managed secret as separate fields, so the
# entrypoint builds DATABASE_URL from DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD when
# DATABASE_URL itself is not set. Locally DATABASE_URL is set and this does nothing.
COPY --chmod=755 <<'PYEOF' /usr/local/bin/docker-entrypoint
#!/app/.venv/bin/python
import os
import sys
from urllib.parse import quote

env = os.environ
if not env.get("DATABASE_URL") and env.get("DB_HOST"):
    url = "postgresql+psycopg://{user}:{password}@{host}:{port}/{name}".format(
        user=quote(env.get("DB_USER", ""), safe=""),
        password=quote(env.get("DB_PASSWORD", ""), safe=""),
        host=env["DB_HOST"],
        port=env.get("DB_PORT", "5432"),
        name=env.get("DB_NAME", "offerkavach"),
    )
    if env.get("DB_SSLMODE"):
        url += "?sslmode=" + quote(env["DB_SSLMODE"], safe="")
    env["DATABASE_URL"] = url

if len(sys.argv) < 2:
    sys.exit("docker-entrypoint: no command given")
os.execvp(sys.argv[1], sys.argv[1:])
PYEOF

RUN mkdir -p /app/.data/storage && chown -R app:app /app/.data
USER app
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/docker-entrypoint"]
CMD ["uvicorn", "offerkavach.main:app", "--host", "0.0.0.0", "--port", "8000"]
