# Полный аудит Codex-доступа к FBM Workspace

**Статус:** дизайн одобрен владельцем 2026-08-13

**Область:** доступ двух коллег с личных Codex/OpenAI-аккаунтов к выделенной Linux reader-VM на Mac mini

## 1. Цель

Дать двум коллегам возможность задавать вопросы о репозитории и разрешённых данных FBM Workspace со своих личных Codex-аккаунтов, не позволяя им изменять проект, и сохранить проверяемый журнал их работы. Журнал должен позволять владельцу восстановить видимую последовательность диалога и локальных действий: кто подключился, что спросил, что ответил Codex, какие команды и инструменты были вызваны и чем они завершились.

Полный текст означает полный пользовательский текст после обязательной маскировки запрещённых секретов. Пароли, bearer-токены, OAuth credentials, TOTP secrets, приватные ключи, зарплаты, индивидуальные ставки, finance keys и конфиденциальное содержимое файлов не должны появляться в архиве даже по запросу владельца.

## 2. Принятые решения

1. `Control this Mac` не используется для коллег: этот режим связывает устройства одного ChatGPT account/workspace и не даёт персональную атрибуцию двум независимым личным аккаунтам.
2. На Mac mini запускается выделенная Ubuntu LTS reader-VM под Lima. Коллеги подключаются к её SSH endpoint из своих Codex desktop apps; host macOS не является их рабочей средой.
3. У каждого коллеги отдельный непривилегированный Linux account внутри reader-VM и отдельный SSH public key. Общий системный account, общий SSH key и общий Codex account запрещены.
4. Коллеги работают только с отдельным read-only snapshot репозитория внутри reader-VM. Host filesystem не монтируется в VM. Рабочий checkout владельца, production VM, Docker socket, credentials, backups и private data им недоступны.
5. Git версионирует конфигурацию, скрипты установки и код проверки. Сами журналы и стенограммы никогда не помещаются в Git.
6. Codex lifecycle hooks устанавливаются как system-managed hooks через `/etc/codex/requirements.toml`, принудительно включаются и не зависят от доверия к project-local hooks.
7. Полные диалоги хранятся в отдельном защищённом conversation archive. Существующий FBM audit продолжает хранить только redacted metadata и хеши; полный текст не записывается в PostgreSQL audit events.
8. Для dedicated reader accounts журналируются все Codex-сессии внутри reader-VM независимо от текущего каталога: смена `cwd` не должна позволять обойти аудит. Личные сессии владельца на host macOS в этот архив не входят.
9. Linux `auditd` независимо фиксирует SSH lifecycle и process-exec metadata reader UID. `auditd` не пишет raw events на диск: root-owned realtime plugin немедленно отбрасывает `EXECVE` argv, `PROCTITLE` и raw record, сохраняя только allowlisted metadata. Так пароль или токен из ошибочно введённой команды не попадает в журнал; полный разрешённый tool payload поступает через managed Codex hooks после redaction.

## 3. Рассмотренные варианты

### 3.1. Linux reader-VM + SSH + отдельные accounts + managed hooks — выбран

Этот вариант даёт независимую идентичность на трёх уровнях: личный Codex account, SSH key и локальный UID. VM не монтирует host filesystem; OS permissions обеспечивают read-only независимо от поведения модели, managed hooks нельзя отключить пользовательским `config.toml`, а Linux audit subsystem фиксирует обход hook path без неподдерживаемого macOS system extension.

### 3.2. Отдельные accounts непосредственно в macOS — отклонён

На актуальной macOS OpenBSM устарел и отключён по умолчанию, а его системная замена Endpoint Security требует подписанного system extension и специального entitlement. Поэтому прямой доступ коллег к host macOS не даёт практически развёртываемую независимую гарантию полного process audit и дополнительно расширяет доступ к host. Выделенная Linux VM с `auditd` уменьшает поверхность доступа и делает контроль проверяемым штатными средствами ОС.

### 3.3. Только персональный MCP

Существующий MCP уже повторно проверяет actor, project grants, scopes и поля ответа и создаёт audit event на каждый вызов. Однако этот путь не даёт коллегам читать репозиторий и не предоставляет владельцу централизованный полный текст их Codex-чатов. Он остаётся обязательным каналом для governed business data, но не заменяет SSH-аудит.

### 3.4. Только Git или shell history

Git видит лишь сохранённые изменения, а shell history не видит вопросы, ответы, чтение файлов, MCP calls и ошибки инструментов. Оба механизма полезны как дополнительная проверка, но не являются журналом Codex-сессии.

## 4. Границы наблюдаемости

Система гарантирует сбор доступных локальному Codex runtime событий:

- `SessionStart`, `SessionEnd`;
- `UserPromptSubmit` с полным текстом запроса;
- `Stop` с последним видимым assistant message;
- `PreToolUse` и `PostToolUse` для Bash/unified exec, `apply_patch`, MCP и поддерживаемых local function tools;
- `PermissionRequest`;
- start/stop subagents и compaction events;
- redacted structural transcript snapshot, если Codex передал `transcript_path`.

Отдельный OS audit слой сохраняет SSH login/logout и process-exec metadata для dedicated reader UIDs. Он нужен для обнаружения команд, запущенных вне документированного Codex hook path, но не подменяет полный Codex transcript.

Система не заявляет доступ к скрытым рассуждениям модели, внутренним событиям сервисов OpenAI или содержимому hosted tools, которые не проходят local hook path. Для hosted Web Search и специализированных путей сохраняются пользовательский запрос и видимый итоговый ответ, но отдельный полный tool event может отсутствовать. Формат `transcript_path` не считается стабильным API: исходный файл архивируется как opaque evidence, а поисковое представление строится из документированных hook fields.

Managed hooks являются сильной обязательной точкой сбора для поддерживаемых событий, но не единственной security boundary. Read-only обеспечивается OS permissions и изоляцией зеркала, а governed data — backend authorization и существующим MCP audit.

## 5. Архитектура доступа

### 5.1. Reader-VM, accounts и SSH

- Ubuntu LTS reader-VM запускается Lima с фиксированной версией образа, без host mounts и без container runtime. Ресурсы VM ограничены; production VM и её сеть не подключаются к reader-VM.
- SSH VM слушает отдельный guest port, проброшенный Lima только на явно заданный частный LAN- или Tailscale-адрес Mac mini. Wildcard/public binding и router port forwarding запрещены.
- Для каждого коллеги создаётся отдельный standard/non-admin Linux account без `sudo` и без членства в группах владельца, Lima/Docker/virtualization и production services.
- SSH разрешён только по персональному public key. Password authentication для этих accounts запрещён.
- TCP/agent/X11 forwarding, tunnels и port forwarding для reader accounts запрещены. Accounts предназначены только для Codex Remote; иной SSH process-exec создаёт alert и остаётся видимым в OS audit.
- Accounts не получают доступ к host macOS, `/etc/codex`, audit archive, production VM data, backup media и secret paths.
- SSH login/logout и UID сохраняются как отдельные metadata events. Отзыв доступа выполняется удалением конкретного public key и блокировкой конкретного account без воздействия на второго коллегу.

### 5.2. Read-only зеркало

Отдельный snapshot размещается в `/srv/fbm` внутри reader-VM вне home коллег. Он принадлежит `root`/служебному account; коллегам выдаются только read и directory traverse permissions. Запись блокируется Linux ownership/mode bits, immutable publish procedure и Codex sandbox, причём host checkout в VM не монтируется.

Владелец обновляет основную ветку в своём checkout. Синхронизация экспортирует явно указанный commit через owner-run host wrapper, копирует bundle/archive в staging reader-VM и вызывает root-owned publisher. Publisher проверяет repository identity, commit и tree, создаёт новый root-owned release и атомарно переключает `/srv/fbm/project`. Коллеги не имеют write access к snapshot, repository metadata, sync script или его configuration. После обновления сохраняются commit SHA, tree hash, timestamp и результат проверки чистоты snapshot.

Symlinks, submodules и worktree metadata проверяются перед публикацией зеркала: путь не должен выводить читателя к owner home, secret paths или production state.

## 6. Архитектура журнала

### 6.1. Managed hook layer

System requirements принудительно включают hooks и добавляют синхронные handlers для событий из раздела 4. Hook command указывает на абсолютный root-owned путь. Пользовательские и plugin hooks могут работать дополнительно, но не могут заменить или отключить managed hooks.

Каждый handler:

1. читает один JSON object из `stdin` с ограничением размера;
2. определяет scope по peer UID: для dedicated reader UID принимает все Codex events, для owner UID канонизирует `cwd` и связанные tool paths и принимает только события проекта;
3. добавляет локальное время получения, hostname и версию event schema;
4. передаёт событие collector через локальный Unix domain socket;
5. ожидает подтверждение durable append.

Для `UserPromptSubmit` и `PreToolUse` отсутствие collector или отрицательное подтверждение блокирует новый prompt/tool call. `PostToolUse` и `Stop` происходят после части действий и не могут отменить уже полученный результат; их ошибка создаёт локальный hook failure и запрещает следующий prompt, пока collector не восстановлен.

### 6.2. Privileged collector

Root-owned systemd service внутри reader-VM принимает события только через локальный Unix socket. Collector определяет peer UID через Linux `SO_PEERCRED` и не доверяет полю username внутри payload. Он сопоставляет UID с разрешённым actor, выполняет redaction, canonical serialization, append и `fsync`, затем возвращает receipt с sequence number и event hash.

Клиентские accounts не могут читать socket responses других клиентов, менять collector executable/configuration, перезаписывать журнал или удалять предыдущие записи. Некорректные, слишком большие, неизвестные или повторно отправленные payloads отклоняются и создают security alert без сохранения запрещённого содержимого.

### 6.3. Event record

Каждая запись содержит как минимум:

- schema version, monotonic sequence number, UTC timestamp и receive timestamp;
- hostname, peer UID и нормализованный actor name;
- repository identity, canonical `cwd` и current commit SHA, если доступен;
- `session_id`, `turn_id`, `tool_use_id` и parent/subagent identifiers, если они переданы;
- hook event, model, permission mode, tool name и outcome;
- redacted full prompt, assistant message, tool input или tool response в зависимости от event;
- payload byte count, truncation/redaction markers и content hash;
- previous event hash и current event hash.

События одной сессии восстанавливаются по `session_id`, затем по sequence number. Повторная доставка идемпотентна по комбинации actor/session/event/tool identifiers и payload hash.

### 6.4. Transcript archive

На `Stop` и `SessionEnd`, когда доступен `transcript_path`, непривилегированный hook client читает только transcript текущего session owner, формирует bounded snapshot и передаёт его collector через hook stream; collector не принимает произвольный filesystem path для чтения. Snapshot рекурсивно обрабатывается как недоверенная структура: все строковые поля проходят size limits и redaction, после чего структурная копия сохраняется отдельно от searchable event index и связывается с event chain своим digest. Нестабильный формат помечается собственной версией и остаётся opaque для бизнес-логики; parser failure не уничтожает уже собранные hook events.

Незавершённая из-за crash сессия может не получить `SessionEnd`. Поэтому prompt/tool/stop events записываются по мере работы, а owner-only recovery job ищет только заранее разрешённые Codex transcript locations reader accounts и добавляет найденный остаток как `recovered_transcript` с явной отметкой происхождения.

## 7. Защита содержимого

До durable append применяется единая политика redaction:

- структурированные mappings проходят `fbm_common.redaction.redact_mapping`;
- свободный текст маскирует Authorization headers, access/refresh tokens, cookies, passwords, private keys, TOTP/recovery codes, connection strings и известные secret formats;
- sensitive filesystem paths не раскрываются коллегам и не копируются в archive;
- salaries, individual rates, finance keys и confidential file contents заменяются типизированными placeholders;
- binary output не сохраняется как текст: записываются media type, размер и digest;
- превышение лимита не приводит к молчаливому обрезанию: запись содержит явный `truncated=true`, исходный размер и digest принятого payload.

Если classifier не может безопасно определить, разрешено ли содержимое, он выбирает redaction. Полнота аудита означает полноту разрешённого пользовательского текста, а не создание копии секретов.

## 8. Хранение, целостность и просмотр

- Event index и transcript blobs находятся вне repository в root-only каталоге на reader-VM disk, который физически хранится на FileVault-protected Mac mini.
- Записи append-only и образуют SHA-256 chain по canonical payload. Ежедневный checkpoint подписывается/хешируется отдельно.
- Archive получает отдельный owner-controlled encrypted backup с независимым key/namespace и repository location, заданным владельцем при развёртывании. Он не смешивается с production PostgreSQL/MinIO backup, не меняет production manifest и не доступен reader accounts.
- Ротация создаёт новые сегменты, не разрывая цепь: первый event нового сегмента ссылается на последний hash предыдущего.
- В MVP автоматическое удаление не выполняется. Disk usage контролируется; приближение к лимиту создаёт alert и блокирует новые reader sessions до безопасного расширения или явно утверждённой retention policy.
- Полный текст доступен только владельцу через owner-only viewer/CLI с фильтрами actor, date, session и event. Коллеги не могут читать собственные или чужие архивы.
- Каждый просмотр, export или утверждённое удаление conversation archive создаёт metadata event в локальной hash chain без копирования текста. Если операция инициирована через авторизованный FBM backend, тот дополнительно создаёт обычный metadata event в существующем FBM audit; локальный viewer не получает прямой доступ к production audit database.

## 9. Связь с существующим FBM audit

MCP Gateway остаётся единственной точкой доступа Codex к governed business data и продолжает записывать personal actor, action, result status и redacted metadata в PostgreSQL hash chain. Local hook archive не заменяет backend authorization и не получает прямой доступ к PostgreSQL, MinIO, Finance Engine или production secrets.

Для MCP call локальная запись сохраняет Codex `session_id`, `turn_id`, `tool_use_id`, tool name и redacted request/response. Если backend response содержит correlation ID, он сохраняется как явная ссылка. При его отсутствии система не выдумывает точную связь: сопоставление по actor/tool/time помечается как inference.

## 10. Failure handling

- Collector unavailable до prompt/tool call: действие блокируется с понятным сообщением владельцу/пользователю.
- Append/fsync failure: receipt не выдаётся, следующий prompt запрещён, создаётся local OS alert.
- Hook timeout: рассматривается как audit failure, а не как успешная запись.
- Hash-chain verification failure: reader access блокируется, evidence не переписывается, владелец следует incident-response runbook.
- Read-only mirror drift или writable path: публикация зеркала и новые reader sessions блокируются.
- Unknown Codex hook schema: raw bounded payload помещается в quarantine после secret filtering; действие блокируется до совместимого обновления collector.

## 11. Проверки и критерии приёмки

Реализация считается готовой, когда свежие тесты подтверждают:

1. Два reader accounts получают разные actor identities; подмена username в payload не меняет UID-derived actor.
2. Reader может читать разрешённые файлы зеркала, но не может создать, изменить, удалить или переименовать файл, изменить Git refs/config или выйти через symlink.
3. Owner checkout остаётся writable владельцу на host macOS и физически не доступен reader-VM; публикация snapshot не изменяет owner checkout.
4. Полный synthetic prompt и assistant answer восстанавливаются в правильном порядке.
5. Bash, unified exec, `apply_patch`, MCP, permission, subagent и compaction fixture events записываются с input/outcome.
6. Secrets, private keys, salaries/rates и confidential fixture contents отсутствуют в event files, blobs, errors и test output.
7. Collector outage блокирует новый prompt и tool call; восстановление collector возвращает работу без повреждения chain.
8. Concurrent events получают уникальную последовательность и валидную hash chain.
9. Изменение/удаление старой записи обнаруживается verifier; segment rotation сохраняет связь.
10. Viewer доступен владельцу и отказан reader accounts; просмотр создаёт metadata audit event.
11. Mirror sync публикует только чистый разрешённый commit и сохраняет commit/tree evidence.
12. Existing MCP authorization, response allowlists и audit tests продолжают проходить без ослабления.
13. Команда reader UID вне Codex hook path видна в Linux audit metadata и создаёт alert; port/tunnel/agent forwarding отклоняются.
14. Lima VM не имеет host mounts; SSH port недоступен через public/wildcard binding и доступен только по утверждённому private network address.

## 12. Документация и эксплуатация

Изменение должно добавить:

- owner runbook установки managed hooks/collector и проверки effective configuration;
- onboarding/offboarding двух SSH reader accounts и отзыв одного ключа;
- инструкцию коллегам по добавлению SSH host в Codex desktop app;
- порядок обновления read-only зеркала;
- команды owner-only просмотра, chain verification и health check;
- disk/rotation/recovery и incident procedures;
- явное уведомление коллег о записи полного разрешённого текста их рабочих чатов.

## 13. Не входит в эту работу

- чтение скрытых chain-of-thought или внутренних OpenAI service events;
- запись личных Codex-сессий коллег, которые выполняются не на этом SSH host;
- общий ChatGPT/Codex account;
- предоставление коллегам shell, SQL, filesystem или environment интерфейса к production services;
- сохранение raw secrets или запрещённых finance/personnel данных;
- автоматическая публикация журнала в Git, Slack, облачное хранилище или внешнюю SIEM;
- изменение бизнес-прав коллег в FBM Workspace сверх существующих personal RBAC/project grants.

## 14. Источники поведения Codex

- Remote connections: <https://learn.chatgpt.com/docs/remote-connections>
- Codex Hooks: <https://learn.chatgpt.com/docs/hooks>
- Managed configuration: <https://learn.chatgpt.com/docs/enterprise/managed-configuration>
