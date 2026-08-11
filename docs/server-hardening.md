# Hardening Linux VM

## Host

- Выделенная VM и непривилегированный пользователь `fbm`; интерактивный root login и SSH password login отключены.
- Full-disk encryption, Secure Boot где доступен, автоматические security updates и синхронизация времени.
- Host firewall: SSH только с owner device, `443` только LAN/Tailscale, deny inbound по умолчанию. `8443` остаётся loopback.
- Docker group эквивалентна root: в неё входит только оператор. Контейнеры не монтируют Docker socket.
- Production checkout, `/etc/fbm`, `/var/lib/fbm` и backup mount недоступны другим Unix users.
- Backup-носитель монтируется только на окно backup/restore; recovery key хранится отдельно.

## Containers

Application containers запускаются non-root, `read_only`, `no-new-privileges`, без capabilities, с отдельными networks и `/tmp` tmpfs. Caddy единственный публикует порты. Image tags immutable; перед rollout выполняются secret scan, tests и backup.

Docker JSON logs ограничены `20m × 10`; Caddy JSON access logs имеют такой же размер/10 файлов/30 дней. Log driver не отправляет данные во внешний SaaS по умолчанию. Никогда не включать request body или authorization header logging.

## Monitoring

- Docker healthchecks: Caddy dependencies, web, MCP, Finance Engine, PostgreSQL, Redis, MinIO, ClamAV, workers.
- `/healthz` сообщает только общий status. OWNER/AUDITOR видят DB, disk и backup freshness в Security Center.
- Alert: disk free < `FBM_MIN_FREE_BYTES` (по умолчанию 5 GiB), backup старше `FBM_MAX_BACKUP_AGE_SECONDS` (26 часов), audit-chain failure, repeated auth/probing.
- Ежемесячно проверять `docker compose images`, OS updates, сертификаты, пользователей, OAuth grants и source identities.

## Запрещённые изменения

Публичные port mappings БД/MinIO/Finance, `privileged`, host network, Docker socket, anonymous MinIO, TLS verification disable, shared account/token, production secrets в `.env` внутри checkout.
