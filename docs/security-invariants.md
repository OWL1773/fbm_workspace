# Security invariants

1. Backend проверяет actor, action, object и field до чтения или сериализации.
2. `workspace-web` и `mcp-gateway` не имеют SQL-доступа к raw finance tables.
3. Finance Engine не публикуется наружу и не доступен MCP по сети.
4. Team DTO не содержит индивидуальных зарплат, ставок или formula trace.
5. Owner DTO существует только в local-only web flow после password + TOTP step-up.
6. Общие Codex project files не содержат credentials или внутреннюю базу знаний.
7. Любой MCP token персонален, ограничен scopes, имеет срок действия и немедленный revoke.
8. Любая выгрузка проходит Export Gateway; raw export не скачивается через MCP.
9. Download grant одноразовый и повторно авторизуется непосредственно перед чтением.
10. Audit events добавляются через insert-only hash-chain function и не изменяются приложением.
11. Secrets и raw finance values отсутствуют в логах, ошибках, metrics, HTML и обычных API.
12. Production data, secrets, Docker socket и backup недоступны devcontainer и Codex development environment.

