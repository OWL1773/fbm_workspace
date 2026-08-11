# Предположения

- Production Python зафиксирован на 3.13; локальная разработка поддерживает 3.14, совместимый с Django 5.2 LTS.
- Используются Django 5.2 LTS, DRF 3.18, FastAPI 0.141, Celery 5.6 и MCP Python SDK 2.x.
- Mac mini запускает production в отдельной Linux VM; владелец остаётся единственным production administrator.
- Linux VM получает минимум 8 ГиБ RAM и 5 ГиБ свободного диска сверх данных приложения; ClamAV резервируется минимум 3 ГиБ RAM. Для снижения кратковременного удвоения памяти при обновлении сигнатур используется `ConcurrentDatabaseReload no`, поэтому новые scan-запросы могут кратко ждать перезагрузки базы.
- Команда состоит из трёх человек, но права и модели не ограничены тремя аккаунтами.
- Tailscale является private-network вариантом по умолчанию, если LAN недостаточно.
- Existing API и Superset предоставляют read-only technical identities или approved dataset endpoints.
- Разрешённые MCP-ответы обрабатываются Codex/OpenAI. Raw finance data и secrets не покидают Finance Engine.
- Внешний зашифрованный backup-носитель физически отделён от основного диска и доступен по расписанию.
