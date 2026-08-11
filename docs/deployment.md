# Production deployment

Целевая среда: отдельная Linux VM на Mac mini, минимум 8 GiB RAM, Docker Engine + Compose, зашифрованный системный диск и отдельный зашифрованный backup-носитель. Команды выполняются владельцем VM из checkout `/opt/fbm/app`.

## 1. Каталоги и конфигурация

```bash
sudo install -d -m 0750 -o fbm -g fbm /opt/fbm/app /var/lib/fbm/releases
sudo install -d -m 0700 -o fbm -g fbm /etc/fbm/secrets /etc/fbm/data-sources
sudo install -d -m 0700 -o fbm -g fbm /var/lib/fbm/backup-status
sudo install -m 0600 -o fbm -g fbm .env.example /etc/fbm/production.env
```

Заполнить все пустые значения случайными независимыми значениями; `FBM_DOMAIN`, origins и `FBM_ALLOWED_HOSTS` должны точно совпадать. `BACKUP_REPOSITORY_PATH` указывает на внешний носитель. Создать mode `0600` файлы:

- `/etc/fbm/secrets/finance_master_key` через `docker run --rm --user "$(id -u):$(id -g)" --entrypoint python -v /etc/fbm/secrets:/out fbm/finance-engine:<tag> -m services.finance_engine.app.cli generate-master-key --output /out/finance_master_key`;
- `finance_internal_token`, `mcp_internal_token`, `backup_db_password`, `restic_password` — независимые random 32+ byte values;
- read-only source credentials в `/etc/fbm/data-sources/`.

В `production.env` установить соответствующие `*_PATH=/etc/fbm/secrets/...`, `DATA_SOURCE_SECRETS_PATH=/etc/fbm/data-sources`, `BACKUP_STATUS_PATH=/var/lib/fbm/backup-status`. Файл и secret-файлы: `0600`, owner `fbm`.

## 2. Preflight и первый запуск

```bash
cd /opt/fbm/app
./scripts/check-secrets.sh
docker compose --env-file /etc/fbm/production.env config --quiet
FBM_IMAGE_TAG=<immutable-tag> docker compose --env-file /etc/fbm/production.env build
FBM_IMAGE_TAG=<immutable-tag> docker compose --env-file /etc/fbm/production.env up -d postgres redis minio minio-init
FBM_IMAGE_TAG=<immutable-tag> docker compose --env-file /etc/fbm/production.env run --rm migrate
FBM_IMAGE_TAG=<immutable-tag> docker compose --env-file /etc/fbm/production.env up -d
docker compose --env-file /etc/fbm/production.env ps
```

Первый OWNER создаётся командой `bootstrap_owner`; password и MFA output передаются через временный каталог mode `0700`, доступный UID контейнера. MFA JSON переносится в password manager и сразу удаляется с VM.

## 3. Сеть и TLS

Разрешить `443/tcp` только LAN/Tailscale peers. Порт `8443` уже bind только к loopback VM; OWNER использует SSH tunnel `ssh -N -L 8443:127.0.0.1:8443 fbm@<vm>`. Установить Caddy root CA на три клиентских устройства. PostgreSQL/Redis/MinIO/Finance Engine наружу не публикуются.

## 4. Эксплуатация

Обновление всегда создаёт backup, применяет forward migrations и проверяет health:

```bash
sudo -u fbm /opt/fbm/app/scripts/update.sh --env-file /etc/fbm/production.env --image-tag <immutable-tag>
```

Rollback меняет только образы и не откатывает schema; при несовместимой миграции используется restore:

```bash
sudo -u fbm /opt/fbm/app/scripts/rollback.sh --env-file /etc/fbm/production.env
```
