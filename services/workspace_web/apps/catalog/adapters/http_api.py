from __future__ import annotations

import ipaddress
import socket
from collections.abc import Mapping
from urllib.parse import urljoin, urlparse

import httpx

from ..query_schema import QueryPlan, QueryResult
from .base import AdapterResultInvalid, AdapterUnavailable, build_result


def _validated_url(config: Mapping[str, object]) -> str:
    base_url = config.get("base_url")
    endpoint = config.get("endpoint", "/query")
    allowed_hosts = config.get("allowed_hosts")
    allow_private = config.get("allow_private_network") is True
    if (
        not isinstance(base_url, str)
        or not isinstance(endpoint, str)
        or not isinstance(allowed_hosts, list)
        or not all(isinstance(host, str) for host in allowed_hosts)
    ):
        raise AdapterUnavailable("HTTP source is not configured")
    parsed = urlparse(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise AdapterUnavailable("HTTP source is not configured")
    if parsed.hostname not in allowed_hosts or endpoint.startswith(("http://", "https://", "//")):
        raise AdapterUnavailable("HTTP source destination denied")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise AdapterUnavailable("HTTP source unavailable") from exc
    for item in addresses:
        address = ipaddress.ip_address(item[4][0])
        if not allow_private and not address.is_global:
            raise AdapterUnavailable("HTTP source destination denied")
    return urljoin(base_url.rstrip("/") + "/", endpoint.lstrip("/"))


class HttpApiAdapter:
    def __init__(self, config: Mapping[str, object], credential: str = "") -> None:
        self._config = config
        self._credential = credential

    def execute(self, plan: QueryPlan) -> QueryResult:
        headers = {"Accept": "application/json"}
        if self._credential:
            headers["Authorization"] = f"Bearer {self._credential}"
        try:
            response = httpx.post(
                _validated_url(self._config),
                json={
                    "dataset": plan.source_identifier,
                    "fields": [item.source_name for item in plan.projections],
                    "filters": [item.model_dump(mode="json") for item in plan.filters],
                    "limit": plan.limit + 1,
                },
                headers=headers,
                follow_redirects=False,
                timeout=max(1.0, min(30.0, plan.statement_timeout_ms / 1000)),
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterUnavailable("HTTP source unavailable") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise AdapterResultInvalid("HTTP source returned invalid JSON") from exc
        rows = payload.get("rows") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise AdapterResultInvalid("HTTP source returned invalid rows")
        normalized = [
            {
                item.name: row.get(item.name, row.get(item.source_name))
                for item in plan.projections
            }
            for row in rows
        ]
        return build_result(normalized, plan)
