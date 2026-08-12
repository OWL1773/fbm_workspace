# Admin runbook

## Ежедневно

- Проверить Security Center: audit chain, HIGH alerts, disk и backup freshness.
- `docker compose --env-file /etc/fbm/production.env ps` — все ожидаемые services healthy.
- Убедиться, что nightly backup завершён и внешний носитель отключён после окна.

## Пользователи

Первый OWNER:

```bash
docker compose --env-file /etc/fbm/production.env run --rm \
  -v /etc/fbm/bootstrap:/bootstrap workspace-web \
  python manage.py bootstrap_owner --email owner@example.test \
  --password-file /bootstrap/owner-password --mfa-file /bootstrap/owner-mfa.json
```

Приглашение (role `ADMIN`, `MEMBER` или `AUDITOR`):

```bash
docker compose --env-file /etc/fbm/production.env run --rm \
  -v /etc/fbm/bootstrap:/bootstrap workspace-web \
  python manage.py invite_user --email person@example.test --role MEMBER \
  --inviter-email owner@example.test --token-file /bootstrap/invite-token
```

Каталог `/etc/fbm/bootstrap` создаётся `0700`, файлы `0600`, доступ на запись выдаётся UID `fbm` из image. Передать одноразовые данные отдельным доверенным каналом и удалить файлы после подтверждения.

Немедленный отзыв:

```bash
docker compose --env-file /etc/fbm/production.env run --rm workspace-web \
  python manage.py revoke_user_access --email person@example.test
```

## Управляемая аналитика Superset

Два credential JSON-файла создаются вне Git в каталоге, заданном `DATA_SOURCE_SECRETS_PATH`, и монтируются read-only как:

- `/run/secrets/data-sources/bi-fbmapi-superset.json`
- `/run/secrets/data-sources/bi-mindful42-superset.json`

Оба файла должны принадлежать оператору production, иметь режим `0600` и содержать только `username`, `password`, `provider` и `refresh`. Не выводить их через `cat`, compose config, shell tracing или логи.

Идемпотентно создать/обновить разрешённый каталог и выдать доступ текущим активным пользователям:

```bash
docker compose --env-file /etc/fbm/production.env run --rm workspace-web \
  python manage.py provision_fbm_analytics --actor owner@example.test
```

Команда не читает и не переносит секреты в БД. Она разрешает только четыре семантических набора: social overview, активные YouTube-каналы за фиксированные 30 календарных дней, API activity summary и агрегаты API/MCP traffic. После добавления или отзыва пользователя повторно запустить команду. Ежемесячно сверять Superset dataset ids и список полей; `auth_user`, персональные платежи и любые SQL expressions запрещены.

## База проектных знаний

Нормативный Markdown импортируется только из одноразового read-only mount. Файл не копируется в checkout и не выводится в логи:

```bash
docker compose --env-file /etc/fbm/production.env run --rm \
  -v /trusted/import/rule.md:/import/source.md:ro workspace-web \
  python manage.py import_markdown_knowledge /import/source.md \
  --project-code ANALYTICS --actor owner@example.test \
  --document-key ru-language-gate \
  --title 'Правила language gate для признаков русскоязычности' \
  --document-version 1.0 --effective-date 2026-07-01
```

Одинаковый SHA-256 и версия импортируются идемпотентно. Другое содержимое под существующей версией отклоняется; для изменения выпускается новая версия. После импорта проверить поиск через `fbm_search_knowledge`, затем выполнить backup и isolated restore verification.

## Обновления и проверки

Использовать только `scripts/update.sh`; он делает secret scan → backup → build → forward migrate → rollout → health. `rollback.sh` возвращает предыдущие images без down migration. После каждого обновления проверить login, разрешённый вопрос, denial hidden field, team cost range и export request.

## Еженедельно/ежемесячно

- Еженедельно: просмотреть users/sessions/OAuth connections, alerts, disk growth, ClamAV updates.
- Ежемесячно: isolated restore drill и `verify-restore.sh`, OS/container dependency update, review source allowlists и dataset field grants.
- Ежеквартально: TOTP recovery review OWNER, finance key rotation dry-run/record verification, threat model и incident contacts.

Не выполнять `docker compose down -v` для production project и не удалять restic snapshots вручную.
