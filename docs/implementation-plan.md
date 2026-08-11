# FBM Workspace — implementation roadmap

Подробный TDD-план: [`docs/superpowers/plans/2026-08-11-fbm-workspace-mvp.md`](superpowers/plans/2026-08-11-fbm-workspace-mvp.md).

## Последовательность

1. Foundation and governance.
2. Database isolation and runtime topology.
3. Identity, sessions, MFA and authorization.
4. Workspace entities and Russian UI.
5. Audit chain and Security Center.
6. Finance Engine and safe product-cost summaries.
7. Data Catalog and governed semantic queries.
8. Export Gateway and private files.
9. OAuth MCP Gateway and Codex profiles.
10. Backup, restore, hardening and acceptance verification.

Каждый этап заканчивается тестами, документацией и отдельным Git-коммитом. Реализация выполняется последовательно: интерфейсы из ранних этапов являются контрактами для следующих.

