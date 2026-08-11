FROM ghcr.io/astral-sh/uv:0.12.3 AS uv
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/packages/fbm_common/src:/app
WORKDIR /app
RUN groupadd --system fbm && useradd --system --gid fbm --home /app fbm
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
COPY packages ./packages
RUN uv sync --frozen --no-group dev
COPY services/finance_engine ./services/finance_engine
USER fbm
CMD ["uvicorn", "services.finance_engine.app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-server-header"]
