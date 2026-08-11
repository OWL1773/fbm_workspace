# Подключение Codex к FBM

Каждый сотрудник использует собственный FBM account и собственный Codex/OpenAI account. Shared token запрещён.

## Один раз на компьютере сотрудника

1. Подключиться к LAN/Tailscale и открыть `https://fbm.internal/`.
2. Установить Caddy root CA, полученный от владельца по доверенному каналу, в системное хранилище сертификатов. Не отключать TLS verification.
3. Скопировать настройки из `examples/codex/team-config.toml.example` в личный Codex config. OWNER использует `owner-config.toml.example`; это добавляет emergency-lock tool, но не открывает точные финансы.
4. Проверить и запустить OAuth:

```bash
codex mcp get fbm
codex mcp login fbm
```

Браузер откроет FBM authorization page. Войти своим FBM email/password/MFA и подтвердить запрошенные scopes. Credential сохраняется в личном credential store Codex, а не в проекте.

## Работа

Можно писать обычным языком:

- «Сколько сейчас активных YouTube-каналов в нашей базе?»
- «Покажи мои активные проекты».
- «Сколько уходит на поддержку maxstat.ru в месяц?»
- «Создай задачу проверить данные» — перед записью Codex запросит подтверждение.

Codex сначала получает разрешённые datasets, затем строит semantic query. SQL от модели backend не принимает. Ответ о себестоимости — только округлённый диапазон; зарплата конкретного человека недоступна даже OWNER через MCP.

## Отзыв и неполадки

Активные подключения видны в web → «Подключения Codex». Нажатие revoke действует на следующий запрос. После revoke выполнить `codex mcp login fbm` для нового подключения.

Если login не открывается: проверить private network, DNS/hosts, доверие CA и системное время. Не вставлять bearer token в чат, `config.toml`, Git или screenshot. Fallback personal token допускается только временно на одном устройстве и отзывается после диагностики.
