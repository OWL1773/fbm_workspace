# Acceptance test

Запуск выполняется только на synthetic fixtures. Production data в pytest/Playwright запрещены.

```bash
uv run pytest -q tests/e2e/test_acceptance.py
uv run pytest -q -m e2e tests/e2e/test_workspace_navigation.py
./scripts/run-security-tests.sh
```

30 обязательных критериев (`AC01…AC30`) проверяют: private ingress; internal-route isolation; MCP/Finance networks; PostgreSQL и MinIO least privilege; append-only audit; OAuth PKCE/redirect/reuse; session limits; local owner step-up/no-store; безопасный team DTO; отсутствие exact-finance MCP; semantic allowlists/parameterization; field filtering; malware/ZIP controls; formula neutralization; one-time download; idempotency; emergency lock; encrypted/checksummed backup; isolated restore; generic health; log rotation.

Playwright проходит реальный browser flow: login личного MEMBER, переход к списку проектов, открытие только разрешённого проекта. При отсутствии Chromium сначала выполнить `uv run playwright install chromium`.

## 25 mandatory security tests

Набор фиксируется не количеством случайных тестов, а конкретными abuse cases:

1. role ceiling + object grant;
2. cross-project UUID denial;
3. inactive/revoked user denial;
4. session fixation rotation;
5. idle expiry;
6. absolute expiry;
7. password + TOTP owner step-up;
8. forged finance-origin denial;
9. team DTO private-field canary;
10. differential probing denial;
11. workspace DB finance denial;
12. finance DB workspace denial;
13. audit UPDATE/DELETE denial;
14. audit chain tamper detection;
15. OAuth PKCE S256;
16. redirect allowlist/open-redirect denial;
17. opaque token hashing;
18. refresh rotation/reuse family revoke;
19. MCP scope and revocation;
20. MCP unknown/raw SQL/shell tool denial;
21. MCP OWNER salary canary;
22. hidden dataset field/filter denial;
23. export self/stale/race denial;
24. formula injection + single-use download;
25. archive traversal/ZIP bomb/malware quarantine.

Exact node IDs и свежий вывод verification gates фиксируются в `docs/test-report.md`; отчёт не редактируется до фактического запуска.
