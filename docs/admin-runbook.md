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

## Обновления и проверки

Использовать только `scripts/update.sh`; он делает secret scan → backup → build → forward migrate → rollout → health. `rollback.sh` возвращает предыдущие images без down migration. После каждого обновления проверить login, разрешённый вопрос, denial hidden field, team cost range и export request.

## Еженедельно/ежемесячно

- Еженедельно: просмотреть users/sessions/OAuth connections, alerts, disk growth, ClamAV updates.
- Ежемесячно: isolated restore drill и `verify-restore.sh`, OS/container dependency update, review source allowlists и dataset field grants.
- Ежеквартально: TOTP recovery review OWNER, finance key rotation dry-run/record verification, threat model и incident contacts.

Не выполнять `docker compose down -v` для production project и не удалять restic snapshots вручную.
