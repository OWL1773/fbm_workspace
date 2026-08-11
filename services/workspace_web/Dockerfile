FROM ghcr.io/astral-sh/uv:0.12.3 AS uv
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/packages/fbm_common/src
WORKDIR /app
RUN groupadd --system fbm && useradd --system --gid fbm --home /app fbm
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
COPY packages ./packages
RUN uv sync --frozen --no-group dev
COPY services/workspace_web ./services/workspace_web
USER fbm
WORKDIR /app/services/workspace_web
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
