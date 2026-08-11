# Finance Engine

## Граница

`finance-engine` — единственный runtime с ролью `fbm_finance` и `finance_master_key`. Ни `workspace-web`, ни `mcp-gateway`, ни workers не читают raw finance tables. Внешнего route нет.

## Хранение и криптография

Private payload шифруется AEAD; data keys хранятся wrapped master key, версии ключей неизменяемы. PostgreSQL содержит ciphertext, nonce, key version и безопасные агрегаты. Master key — Docker secret вне репозитория. Rotation создаёт новую версию; существующие записи проверяются и мигрируются контролируемо.

## Командная себестоимость

Для продукта и закрытого календарного месяца Finance Engine создаёт immutable snapshot. Team DTO содержит только `cost_min`, `cost_max`, `currency`, `period`, `policy_version`. По умолчанию минимум три contributors, шаг округления 25 000 ₽, half-width не меньше 25 000 ₽ и 5% exact total. Индивидуальный сотрудник не является параметром team запроса.

Пример разрешённого ответа: «поддержка maxstat.ru стоит 175–250 тыс. ₽ в месяц». Ответ «зарплата руководителя — …» невозможен: такого поля нет в team DTO и MCP tools.

## Exact details

Доступны только OWNER через `https://finance.fbm.local:8443`, опубликованный на loopback Mac mini. Требуются действующая основная сессия, совпадающий fingerprint и повторный password + TOTP; sensitive session живёт 15 минут. Страницы и ответы `Cache-Control: no-store`. OWNER MCP также получает только team range.

## Защита от probing

Минимальный contributor threshold, широкое округление, immutable approved inputs, rate limit и fingerprints близких запросов. Подозрительная серия расширяет диапазон или получает denial и SecurityAlert. Любой расчёт и отказ аудитируются без private values.
