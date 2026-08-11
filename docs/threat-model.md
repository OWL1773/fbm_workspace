# Threat model

## Активы

RESTRICTED: зарплаты, индивидуальные ставки, finance keys, TOTP/recovery secrets, passwords, OAuth/access/download tokens, source credentials. CONFIDENTIAL: клиентские файлы, точные выгрузки, непубличные project данные. INTERNAL: обычные задачи, безопасные агрегаты и разрешённые метаданные.

## Субъекты и доверие

- OWNER администрирует VM и имеет exact finance только после local-only step-up.
- ADMIN управляет обычной рабочей областью, но не видит exact finance.
- MEMBER работает только с явно выданными проектами/datasets.
- AUDITOR читает Security Center и audit, но не бизнес-данные автоматически.
- Codex/OpenAI — внешний обработчик только уже разрешённых вопросов и результатов, не security boundary.
- API/Superset/DB источники считаются потенциально ошибочными и доступны только read-only adapters.

## Основные угрозы и меры

| Угроза | Контроль | Остаточный риск |
|---|---|---|
| Сотрудник спрашивает зарплату начальника | finance fields отсутствуют в catalog/MCP schema; policy отбрасывает unknown fields; canary-тесты | Сотрудник может знать данные из другого источника |
| Вывод ставки разностью агрегатов | минимум 3 contributors, широкое округление, закрытый месяц, probing/rate detection | Повторные знания вне системы могут сузить оценку |
| Украденный OAuth token | короткий access token, hashed storage, refresh rotation/reuse revoke, per-request active-user check | Доступ до revoke/expiry |
| Shared credentials | invite-only users, personal OAuth/PAT, запрет secret в shared config | Пользователь может вручную передать свой token |
| IDOR | queryset/object permission до lookup/serialization, generic 404 | Ошибка в новом endpoint — поэтому нужны negative tests |
| Prompt/SQL injection | MCP не принимает SQL; semantic schema `extra=forbid`; parameterized adapters | Уязвимость конкретного source API |
| Вынос через export | policy, approval, immutable job, formula neutralization, one-time grant, no bytes in MCP | Одобренный пользователь может скопировать файл после выдачи |
| Malware/zip bomb | quarantine, ClamAV, size/count/ratio limits | Zero-day вредоносный формат |
| Логи раскрывают секрет | redaction allowlists, generic errors, no-store, response canaries | Ошибка вне централизованного logger |
| Компрометация Mac/VM root | VM boundary, non-root services, encrypted backup, host firewall | root остаётся полным доверенным субъектом |
| Повреждение audit | append-only DB function, mutation trigger, hash chain, checkpoint в backup | DB superuser может переписать БД и backup вместе |
| Ransomware/удаление | зашифрованный внешний restic repository, GFS, периодический isolated restore | Постоянно подключённый носитель доступен host root |

## Abuse cases, обязательные для регрессии

Cross-project UUID, hidden dataset field/filter, raw SQL, owner salary over MCP, refresh reuse, revoked user/token, forged finance origin, stale step-up, double approval, double download, CSV formula, archive traversal, zip bomb, audit update/delete, backup credential write, internal API through Caddy.

## Security assumptions

LAN/Tailscale и host-only finance routing настроены отдельно от приложения; DNS не является контролем авторизации. Владелец обновляет VM и физически контролирует backup-носитель. Production secret-файлы имеют mode `0600`, каталог — `0700`.
