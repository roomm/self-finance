FROM python:3.15-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

COPY alembic.ini ./
COPY migrations ./migrations

EXPOSE 8000


FROM base AS dev

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn bank_poc.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app/src"]


FROM base AS prod

RUN useradd --system --uid 1000 --no-create-home app \
    && mkdir -p /app/data \
    && chown app /app/data
USER app

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn bank_poc.main:app --host 0.0.0.0 --port 8000"]
