FROM python:3.13-slim-bookworm

ARG USERNAME=fbmdev
RUN groupadd --gid 1000 "$USERNAME" \
    && useradd --uid 1000 --gid 1000 --create-home "$USERNAME"
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /usr/local/bin/uv
WORKDIR /workspace
USER fbmdev

