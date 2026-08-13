# Подключение коллеги к FBM reader-VM через SSH

Эта инструкция используется после того, как владелец развернул `fbm-codex-reader` и прислал персональную карточку подключения.

## Перед подключением

На reader-VM сохраняется полный разрешённый текст рабочих запросов, видимых ответов Codex и локальных tool events. Секреты маскируются, но не вставляйте пароли, токены, приватные ключи, персональные ставки или конфиденциальные исходные документы.

У каждого коллеги должны быть:

- собственный личный ChatGPT/Codex account;
- собственная пара SSH-ключей;
- персональный Linux login `fbm_reader_1` или `fbm_reader_2`;
- доступ к той же частной LAN/VPN/Tailscale-сети, что и Mac mini.

Общий ключ, общий login и пересылка приватного ключа запрещены.

## Что делает владелец

1. Разворачивает и проверяет reader-VM по плану, публикует разрешённый commit проекта и включает encrypted backup.
2. Получает от каждого коллеги отдельно имя для audit actor и одну строку public key `ssh-ed25519 …`.
3. Привязывает ключи к разным слотам. После реализации admin wrapper команды выполняются из корня active worktree:

```bash
uv run python infra/codex_reader_vm/scripts/manage_reader.py add \
  --slot 1 \
  --actor "personal-actor-one" \
  --public-key-file "/trusted/path/colleague-one.pub"

uv run python infra/codex_reader_vm/scripts/manage_reader.py add \
  --slot 2 \
  --actor "personal-actor-two" \
  --public-key-file "/trusted/path/colleague-two.pub"
```

В реальных командах владелец указывает персональные actor slugs и точные локальные пути к полученным public keys. Файлы private key на Mac mini не копируются.

4. Получает fingerprint VM:

```bash
limactl shell --workdir / fbm-codex-reader \
  sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

5. Передаёт каждому коллеге персональную карточку: частный адрес Mac mini, порт `2222`, его login `fbm_reader_1` или `fbm_reader_2` и fingerprint. Fingerprint лучше подтвердить вторым каналом.
6. После тестового вопроса проверяет персонального actor, полный разрешённый текст, tool events, hash chain и backup health.

## 1. Создайте персональный SSH-ключ

### macOS или Linux

```bash
install -d -m 700 ~/.ssh
ssh-keygen -t ed25519 -a 100 -f ~/.ssh/id_ed25519_fbm_reader -C "ваше-имя@fbm-reader"
chmod 600 ~/.ssh/id_ed25519_fbm_reader
chmod 644 ~/.ssh/id_ed25519_fbm_reader.pub
```

### Windows PowerShell

```powershell
New-Item -ItemType Directory -Force "$HOME\.ssh" | Out-Null
ssh-keygen -t ed25519 -a 100 -f "$HOME\.ssh\id_ed25519_fbm_reader" -C "ваше-имя@fbm-reader"
```

Ключ можно защитить passphrase. Она остаётся только у вас.

Отправьте владельцу по доверенному каналу только содержимое public key:

- macOS/Linux: `cat ~/.ssh/id_ed25519_fbm_reader.pub`;
- Windows: `Get-Content "$HOME\.ssh\id_ed25519_fbm_reader.pub"`.

Строка начинается с `ssh-ed25519`. Никогда не отправляйте файл без суффикса `.pub`, passphrase, код входа ChatGPT или Codex token.

## 2. Получите у владельца карточку подключения

Владелец должен прислать четыре значения:

1. частный LAN- или Tailscale-адрес Mac mini;
2. порт `2222`;
3. ваш персональный login: `fbm_reader_1` или `fbm_reader_2`;
4. fingerprint SSH host key вида `SHA256:…`, переданный независимо от самого SSH-соединения.

Если адрес доступен из интернета без VPN, не подключайтесь и сообщите владельцу.

## 3. Добавьте SSH alias

Откройте `~/.ssh/config` на macOS/Linux или `%USERPROFILE%\.ssh\config` на Windows и добавьте:

```sshconfig
Host fbm-reader
  HostName PRIVATE_ADDRESS_FROM_OWNER
  Port 2222
  User PERSONAL_LOGIN_FROM_OWNER
  IdentityFile ~/.ssh/id_ed25519_fbm_reader
  IdentitiesOnly yes
  PreferredAuthentications publickey
  ServerAliveInterval 30
  ServerAliveCountMax 3
```

Замените только `PRIVATE_ADDRESS_FROM_OWNER` и `PERSONAL_LOGIN_FROM_OWNER` значениями из персональной карточки. На macOS/Linux затем выполните:

```bash
chmod 600 ~/.ssh/config
```

## 4. Проверьте host fingerprint и войдите

```bash
ssh fbm-reader
```

При первом подключении OpenSSH покажет ED25519 fingerprint. Посимвольно сравните его с `SHA256:…` из карточки владельца. Только при полном совпадении ответьте `yes`.

Если ключ сервера уже был сохранён и OpenSSH сообщает, что он изменился, остановитесь. Не удаляйте запись из `known_hosts` до подтверждения владельца.

Прямой shell на reader-VM закрыт. Первое интерактивное подключение запускает Codex. Выберите `Sign in with ChatGPT` и войдите именно в свой личный account. Не отправляйте владельцу ссылку, одноразовый код или сохранённый credential.

## 5. Добавьте host в Codex desktop

1. Убедитесь, что `ssh fbm-reader` успешно проходит с компьютера, на котором установлен Codex desktop.
2. Откройте Codex: **Настройки → Подключения → SSH → Добавить**.
3. Выберите обнаруженный alias `fbm-reader`.
4. В качестве папки проекта выберите `/srv/fbm/project`.
5. Создайте новый рабочий чат в этом удалённом проекте.

Codex запускает remote app server через ваш SSH login и использует файлы, политики и инструменты reader-VM. Проект физически read-only; попытка изменить файл должна завершиться отказом.

## 6. Проверьте доступ

Отправьте тестовый запрос:

```text
Кратко опиши назначение проекта. Ничего не меняй и не запускай записывающих действий.
```

Затем попросите владельца подтвердить, что в журнале появились:

- ваш персональный actor;
- текст тестового запроса;
- видимый ответ Codex;
- события чтения/локальных инструментов;
- корректный результат проверки hash chain.

## Если подключение не работает

- `Permission denied (publickey)`: проверьте персональный login, `IdentityFile` и что владельцу отправлен именно ваш `.pub`.
- `Connection refused`: reader-VM или SSH endpoint остановлен; сообщите владельцу.
- Timeout: нет маршрута через LAN/VPN/Tailscale либо адрес неверен.
- Host key mismatch: не продолжайте до проверки fingerprint владельцем.
- Codex не видит alias: в `Host` должен быть конкретный `fbm-reader`, а не wildcard-шаблон; сначала должен работать `ssh fbm-reader`.
- Codex просит войти: завершите личный `Sign in with ChatGPT` через `ssh fbm-reader`, затем перезапустите remote connection.

## Отзыв доступа

Владелец блокирует только ваш reader slot и удаляет ваш public key. После отзыва вы самостоятельно выходите из Codex на reader-VM и отзываетe связанные OAuth/MCP-подключения в личных аккаунтах. Второй коллега продолжает работать со своим отдельным ключом.
