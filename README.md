# VPN-Конструктор

Бесплатная сборка VPN-подписок: GitHub Actions раз в час собирает открытые VLESS-конфиги, проверяет реальную задержку через Xray-core и оставляет только **топ-30 живых серверов**. Каждый сервер может отдаваться двумя профилями: **XHTTP + Reality** (Android/desktop) и **TCP + Reality + Vision + fragment** (iOS). Для обхода белых списков есть отдельный `whitelist.json` с цепочкой **RU relay → зарубежный VPS**. Небольшой Python-сервис на **Netrun** проверяет персональный токен и только после этого отдаёт подписку.

Telegram-бота нет. Управление клиентами — локальный `manager.py` на стандартной библиотеке Python.

## Архитектура

```text
┌─────────────────────┐      каждый час          ┌──────────────────────────┐
│ Открытые источники  │ ───────────────────────> │ GitHub Actions           │
│ VLESS / Reality     │                          │ aggregator/run.py        │
└─────────────────────┘                          │ + xray-knife (latency)   │
                                                 └────────────┬─────────────┘
                                                              │ топ-30
                                                              v
                                                   web/subscriptions/auto.json
                                                              │
                                                              │ GitHub API / CONFIG_URL
                                                              v
┌─────────────────────┐     token + дата      ┌──────────────────────────────┐
│ Клиент (Happ,        │ ───────────────────> │ Netrun worker (Docker)       │
│ INCY, OneXray)       │  /sub/auto.json       │ Flask + gunicorn, порт 8080  │
│                     │ <─────────────────── │ проверка clients.json         │
└─────────────────────┘  200 JSON или 403     └──────────────────────────────┘
                                                              ^
                                                              │ sync
                                                   ┌─────────────────────┐
                                                   │ manager.py          │
                                                   │ clients.json        │
                                                   └─────────────────────┘
```

## Как работает защита ссылок

1. `manager.py add` генерирует случайный токен через `secrets` + `hashlib` и сохраняет клиента в `clients.json`.
2. Клиент получает ссылку:

   ```text
   https://<сервис>.netrun.io/sub/auto.json?token=<токен>
   ```

3. Netrun-воркер читает `clients.json` (из файла, секрета `CLIENTS_JSON` или `/data`) и ищет токен.
4. Если токена нет или `expires_at` уже в прошлом — ответ `403 Forbidden`.
5. Если токен действителен — воркер отдаёт содержимое `auto.json` с `Content-Type: application/json`.

Важно: **проверка токена работает только тогда, когда `auto.json` нельзя получить в обход**. Если файл одновременно опубликован через GitHub Pages или лежит в публичном репозитории, любой желающий скачает его напрямую. Поэтому:

- отключите GitHub Pages;
- сделайте репозиторий приватным и дайте Netrun токен с правом **Contents: Read-only**;
- либо не храните `auto.json` в открытом доступе.

Подробности — в [DEPLOY_NETRUN.md](DEPLOY_NETRUN.md).

## Имена серверов в подписке

Публичные источники приходят с рекламными названиями (`🇩🇪 Бесплатный VPN
tg:VLESSFORU 🇩🇪 t.me/rjsxrd`, `🌐 🔥Join+Telegram:@Farah_VPN🟣 12`). Воркер
переписывает fragment каждой ссылки перед выдачей — `netrun_worker/naming.py`:

- страна берётся из флага (`🇩🇪` → `Германия`), протокол — из `type`;
- реклама, ссылки на каналы и служебные пометки вырезаются;
- если в названии не осталось читаемого текста, показывается хост
  (`Сервер · h1clayd.click · XHTTP`);
- одинаковые имена получают номер (`США · XHTTP 2`).

Параметры подключения (`security`, `pbk`, `type`, `path`, `sni`) не меняются —
только имя профиля. Это же имя видят Happ и INCY на iOS.

## Структура

```text
aggregator/                 # сборщик конфигов
  sources/sources.json      # источники VLESS/Reality (auto + whitelist)
  health/latency.py         # xray-knife, проверка задержки, TCP-fallback
  run.py                    # точка входа: парсинг → пинг → топ-30 → JSON/TXT
web/subscriptions/          # auto.json, whitelist.json, *.txt (результат сборки)
netrun_worker/
  app.py                    # Flask-воркер с проверкой токена
  naming.py                 # читаемые имена серверов в подписках
  licensing.py              # подписанные лицензии (HMAC, без БД)
  plans.py                  # тарифы в рублях и звёздах
  trials.py                 # учёт пробных периодов
  Dockerfile                # образ для Netrun, порт 8080
  requirements.txt          # Flask, gunicorn, requests
  clients.json              # создаётся manager.py sync (в .gitignore)
  auto.json                 # резервная копия подписки (в .gitignore)
manager.py                  # управление клиентами, только stdlib
clients.json                # локальная база клиентов (в .gitignore)
stats.txt                   # статистика (в .gitignore)
.github/workflows/
  aggregator.yml            # сборка и коммит конфигов
DEPLOY_NETRUN.md            # инструкция по Netrun
```

## Быстрый старт

### 1. Настройте `.env`

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Заполните:

```env
SUB_SECRET_KEY=случайная_строка
NETRUN_BASE_URL=https://<ваш-сервис>.netrun.io
```

`NETRUN_BASE_URL` — адрес без `/sub/auto.json`, точный URL покажет кабинет Netrun.

### 2. Разверните воркер

```bash
python manager.py sync
```

Соберите ZIP из содержимого `netrun_worker/` и загрузите на Netrun. Пошагово: [DEPLOY_NETRUN.md](DEPLOY_NETRUN.md).

### 3. Добавьте клиента

```bash
python manager.py add --name "Иван" --days 30
```

Скрипт создаст токен, запишет клиента в `clients.json`, пересоберёт ссылки и обновит `netrun_worker/clients.json`.

### 4. Обновите данные в Netrun

- вариант A: загрузите новый ZIP;
- вариант B: обновите секрет `CLIENTS_JSON`;
- вариант C: замените `clients.json` в `/data`.

### 5. Проверьте

```bash
python manager.py stats
python manager.py check --status active
python manager.py check --status expired
```

## Команды `manager.py`

| Команда | Что делает |
|---|---|
| `python manager.py add --name "Иван" --days 30` | Добавить клиента |
| `python manager.py renew --name "Иван" --days 30` | Продлить подписку |
| `python manager.py stats` | Таблица в консоль + `stats.txt` |
| `python manager.py check --status active` | Только активные |
| `python manager.py check --status expired` | Только истёкшие |
| `python manager.py check --status all` | Все клиенты |
| `python manager.py check --name "Иван"` | Один клиент |
| `python manager.py sync` | Пересобрать ссылки и `netrun_worker/` |
| `python manager.py --base-url https://x.netrun.io sync` | Разово переопределить адрес |

## Автоматическая сборка конфигов

`.github/workflows/aggregator.yml` запускается раз в час, вручную и на каждый
push, который затрагивает `aggregator/**`, `tests/**` или `requirements.txt`:

1. ставит Python-зависимости и Go 1.27;
2. собирает `xray-knife` из исходников (`go install ...@v11.5.0`);
3. проверяет, из какой страны идёт запуск, и предупреждает, если это не РФ;
4. запускает `python -m aggregator.run`: парсинг XHTTP/TCP → дедупликация →
   реальный HTTP-тест через Xray-core с конкурентностью 50 и фрагментацией
   TLS ClientHello → сортировка по задержке → топ-30 в `auto.json` и топ-10
   в `whitelist.json` через RU relay. XHTTP-серверы получают 60 % слотов,
   TCP+Vision остаётся fallback для iOS и старых ядер;
5. проверяет JSON/TXT (только `firefox`, `stream-one`, без flow на XHTTP,
   без Reality через CDN) и синхронизирует `netrun_worker/`;
6. коммитит `web/subscriptions/` и `netrun_worker/` в `main`.

Таймаут job — 45 минут. Cron — `0 * * * *`: частая массовая проверка прокси
повышает риск блокировки аккаунта GitHub.

Netrun-воркер забирает свежий `auto.json` через GitHub API или `CONFIG_URL` и кэширует его на `CACHE_TTL` секунд (по умолчанию 60). Пересобирать контейнер при обновлении конфигов не нужно.

### Проверка «из России»

`xray-knife` не умеет работать через внешний прокси, поэтому страну проверки
определяет раннер. GitHub-hosted раннер находится вне РФ, и его пинг — это
задержка из дата-центра GitHub, а не из России.

Для настоящего RU-отбора:

1. Подключите self-hosted runner в России (Linux).
2. В настройках репозитория → **Variables** создайте `RU_RUNNER_LABELS`:

   ```json
   ["self-hosted","linux","ru"]
   ```

3. Workflow автоматически выберет этот раннер вместо `ubuntu-latest`.
   Шаг «Show test origin» печатает страну и выдаёт `::warning::`, если это не RU.

Без RU-раннера сборка не падает: топ-30 строится по задержке из той точки,
где запущен workflow. Это лучше, чем ничего, но не гарантирует скорость
именно из России.

### RU relay для whitelist

`whitelist.json` собирает цепочку «клиент → RU VPS → зарубежный VPS».
Ссылка на RU relay задаётся секретом `RU_RELAY_LINK`:

```text
vless://<UUID>@<RU_IP>:443?security=reality&sni=gosuslugi.ru&pbk=<PUBLIC_KEY>&sid=<SHORT_ID>&type=tcp&flow=xtls-rprx-vision
```

Требования: Timeweb/VDSina/Selectel, Reality + Vision, порт 443,
SNI `gosuslugi.ru`. Yandex Cloud не используем: его AS блокируется.
Если секрет не задан, workflow попробует выбрать живой igareck-узел; если
и его нет, `whitelist.json` не перезаписывается.

### Обновление топ-30

Топ пересобирается при каждом запуске workflow. Вручную:

```bash
python -m aggregator.run
```

Локально нужен `xray-knife`. Если его нет, включается TCP-fallback (TCP RTT,
без проверки самого прокси). Быстрая сборка без проверки — `SKIP_LATENCY=1`.

## Мобильные клиенты и совместимость

JSON-подписка (`auto.json`) собирается из двух профилей:

- `proxy-xhttp-N` — XHTTP + Reality (для Cloudflare CDN допускается XHTTP + TLS):
  `network: "xhttp"`, `security: "reality"`, `xhttpSettings.mode: "stream-one"`,
  `flow: ""`;
- `proxy-tcp-N` — TCP + Reality + Vision:
  `network: "tcp"`, `security: "reality"`, `flow: "xtls-rprx-vision"`,
  `fragment: {packets: "tlshello", length: "100-200", interval: "10-20"}`;
- `fingerprint: "firefox"` во всех профилях;
- без `ws`, `mux`, `sockopt`, `balancers`, `burstObservatory`, `geoip:ru`,
  `geosite:category-ru`;
- до 30 серверов (`json_max_outbounds: 30`), отсортированных по задержке.
  У сервера с двумя рабочими транспортами будет два outbound с одним `N`.

Второй профиль для лучших серверов проверяется реально: если сервер не
поднял XHTTP/TCP на том же порту, xray-knife его отбросит. В JSON попадают
только подтверждённые профили.

Whitelist-режим (`whitelist.json`) использует те же профили, но:

- это лучшие зарубежные серверы из auto (до 10), каждый — через цепочку
  **RU relay → зарубежный VPS**;
- RU relay — VLESS Reality на Timeweb/VDSina/Selectel с SNI `gosuslugi.ru`
  (Yandex Cloud не используем: его AS блокируется); ссылка задаётся
  секретом `RU_RELAY_LINK` или автоматически выбирается из igareck;
- в JSON у целевых outbound есть `streamSettings.sockopt.dialerProxy =
  "wl-relay"`, сам `wl-relay` идёт напрямую;
- `security: "tls"` разрешён для whitelist-режима
  (`whitelist.allow_tls_vision`);
- если живого relay нет, `whitelist.json` **не перезаписывается**;
- в `routing.rules` нет `geoip:ru` и `geosite:category-ru`: весь трафик идёт
  в туннель, а не напрямую.

Такой JSON отдаётся с `Content-Type: application/json` и содержит полный
Xray-конфиг с секциями `inbounds` и `outbounds`. Его понимают **Happ**,
**INCY** и **v2RayTun** (Xray-core, Android/iOS), а также OneXray и v2rayNG
(custom config).

Почему это работает в 2026: XHTTP маскирует поток под обычный HTTP,
Reality подставляет настоящий TLS чужого домена, Vision убирает
TLS-in-TLS, фрагментация не отдаёт SNI одним пакетом, а `firefox`
совпадает с массовым браузерным JA3/JA4. WS + TLS и gRPC по-прежнему
исключены: ТСПУ детектирует их по характеру трафика.

Полный список серверов остаётся в `web/subscriptions/auto_all.txt` и
`whitelist_all.txt` — как резервная ссылочная подписка.

## Как проверить, что в JSON попали лучшие серверы

```bash
# 1. Посмотреть лог отбора: задержки, профили и источники
python -m aggregator.run 2>&1 | Select-String "Живых|ms  |второй профиль"

# 2. Проверить структуру auto.json
python - <<'PY'
import json
cfg = json.load(open("web/subscriptions/auto.json", encoding="utf-8"))
servers = [o for o in cfg["outbounds"] if o["protocol"] == "vless"]
print("профилей:", len(servers))
for o in servers[:8]:
    u = o["settings"]["vnext"][0]
    s = o["streamSettings"]
    print(o["tag"], u["address"], u["port"], s["network"], s["security"],
          o["settings"]["vnext"][0]["users"][0]["flow"],
          o.get("fragment", {}).get("packets"))
text = json.dumps(cfg, ensure_ascii=False).lower()
for bad in ('"ws"', '"mux"', '"sockopt"', '"balancers"', "geoip:ru", "geosite:category-ru"):
    assert bad not in text, bad
assert all(o["streamSettings"]["network"] in ("xhttp", "tcp") for o in servers)
PY

# 3. Перепроверить топ вручную через xray-knife с фрагментацией
xray-knife http -f web/subscriptions/auto_all.txt -t 50 -o check.json \
  -x json --sort --timeout 10000 --mdelay 8000 --prescan --diagnose=false \
  --fragment 100-200,tlshello
```

`xray-knife` принимает фрагментацию в формате `packets,length[,interval]`.
Запись `100-200,tlshello` из задачи нормализуется в
`tlshello,100-200` (см. `normalize_fragment_spec`) и передаётся ядру
именно в таком виде.

В `check.json` успешные серверы имеют `status: "passed"` или
`"semi-passed"` и положительный `delay`. Именно они попадают в топ-30.


## Переменные Netrun

Задаются в кабинете Netrun, не в `.env`:

| Переменная | Назначение |
|---|---|
| `GITHUB_REPO` | `USER/REPO`, откуда читать подписки |
| `GITHUB_BRANCH` | Ветка, по умолчанию `main` |
| `CONFIG_PATH` | `web/subscriptions/auto.json` |
| `SUBSCRIPTIONS_DIR` | Каталог остальных файлов, по умолчанию `web/subscriptions` |
| `GITHUB_TOKEN` | Read-only токен для приватного репозитория |
| `CLIENTS_JSON` | JSON или base64(JSON) вместо файла клиентов |
| `CLIENTS_FILE` | Путь к файлу, например `/data/clients.json` |
| `AUTO_FILE` | Локальный резервный `auto.json` |
| `WHITELIST_FILE` | Локальный резервный `whitelist.json` |
| `AUTO_TXT_FILE`, `AUTO_HAPP_TXT_FILE` | Локальные резервные TXT-подписки |
| `WHITELIST_TXT_FILE`, `WHITELIST_HAPP_TXT_FILE` | Локальные whitelist TXT |
| `CONFIG_URL` | Прямой URL `auto.json` |
| `PROFILE_TITLE` | Имя подписки, максимум 25 символов |
| `PROFILE_UPDATE_INTERVAL` | Автообновление в часах |
| `SUBSCRIPTION_TOTAL_BYTES` | Лимит трафика для `subscription-userinfo` |
| `SUPPORT_URL`, `PROFILE_WEB_PAGE_URL` | Необязательные ссылки в клиенте |
| `HIDE_URL`, `SUBSCRIPTION_ALWAYS_HWID_ENABLE`, `NO_LIMIT_XHTTP_ENABLED` | Happ-переключатели (`1`/`0`) |
| `SUB_EXPIRE_DAYS`, `SUB_EXPIRE_BUTTON_LINK`, `SUB_EXPIRE_TEXT` | Баннер окончания подписки |
| `WEBRTC_SOCKS5` | SOCKS5-адрес для `/sub/webrtc.txt` |
| `CACHE_TTL` | Время кэша в секундах |
| `PORT` | Netrun задаёт сам |

Маршруты воркера:

```text
/sub/auto.json          /sub/whitelist.json
/sub/auto.txt           /sub/whitelist.txt          (INCY)
/sub/auto_happ.txt      /sub/whitelist_happ.txt     (Happ)
/sub/incy.txt                                       (INCY на iPhone: TCP+Reality+Vision)
/sub/webrtc.txt
```

Все маршруты требуют `?token=<TOKEN>` и отдают заголовки `profile-title`,
`profile-update-interval`, `subscription-userinfo`, `hide-url` и другие
Happ/INCY-параметры. Приложение ShieldVPN не хранит токен: после входа оно
запрашивает `/sub/auto_happ.txt?user=<UID>` (Firebase UID либо e-mail в
локальном режиме). Валидный по формату `user` получает `200`, иначе `403`.
Криптографическая проверка Firebase ID Token — следующий шаг: для неё нужен
`FIREBASE_PROJECT_ID` и сервисный аккаунт.

## Ограничения

- Netrun Free Tier: 1 проект, 256 МБ RAM, 0.25 vCPU, 2 ГБ диска, сон после 15 минут простоя.
- Netrun запрещает размещать VPN/прокси-серверы. Этот проект — только API подписок; сами узлы Xray/VLESS остаются внешними.
- GitHub Pages не проверяет токены. Не используйте его как публичный источник `auto.json`, если нужна реальная защита.
- Если делаете репозиторий приватным, GitHub Actions расходует бесплатные минуты. Уменьшите частоту cron при необходимости.

## Локальная разработка

```bash
python -m aggregator.run          # собрать конфиги
python manager.py add --name Test --days 7
python manager.py stats

cd netrun_worker
python -m venv .venv
pip install -r requirements.txt
python app.py                     # http://127.0.0.1:8080
```

---

# ShieldVPN (Android-клиент)

`ShieldVPN/` — форк v2rayNG с одним экраном «Подключиться», умным автовыбором
серверов, локальным обходом DPI для YouTube и входом по аккаунту. Подробности
архитектуры — в [ShieldVPN/README_SHIELD.md](ShieldVPN/README_SHIELD.md).

## Скриншоты

| Главный экран | Выбор сервера | Вход |
|---|---|---|
| ![Главный экран](docs/screenshots/app-main.png) | ![Выбор сервера](docs/screenshots/app-servers.png) | ![Вход](docs/screenshots/app-login.png) |

[Лендинг `site/` целиком](docs/screenshots/site.png).

## Сайт-визитка и GitHub Pages

Статический лендинг лежит в [`site/`](site) (HTML + CSS + JS, без сборки):

- `site/index.html` — заголовок, три преимущества, большая кнопка «Скачать APK», инструкция установки;
- `site/styles.css` — тёмный минимализм, адаптивность до 320 px;
- `site/app.js` — подтягивает последний релиз через GitHub API, но статическая ссылка на `/releases/latest` работает и без него.

Публикация:

1. Запушьте репозиторий на GitHub.
2. **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. Workflow [`.github/workflows/pages.yml`](.github/workflows/pages.yml) сам задеплоит `site/` при каждом изменении в этой папке.
4. Адрес будет `https://<логин>.github.io/vpn-constructor/`.

Локальная проверка:

```bash
cd site && python -m http.server 8080
# http://127.0.0.1:8080
```

## Релизы APK

Workflow [`.github/workflows/build.yml`](.github/workflows/build.yml) собирает
APK по тегу и прикрепляет файлы к GitHub Release:

```bash
git tag v1.0.0
git push origin v1.0.0
```

Собираются два APK по ABI (`arm64-v8a`, `armeabi-v7a`) размером ~36 МБ каждый:
универсальный файл весит ~48 МБ из-за 23 МБ `geoip.dat` и ядра Xray под две
архитектуры. Если универсальный APK нужен локально:

```powershell
cd ShieldVPN
.\gradlew.bat assemblePlaystoreRelease              # universal
.\gradlew.bat assemblePlaystoreRelease "-PABI_FILTERS=arm64-v8a;armeabi-v7a"   # per-ABI
```

Секреты репозитория (все опциональны, кроме подписи для магазинов):

| Секрет | Назначение |
|---|---|
| `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS`, `KEY_PASSWORD` | release-подпись; без них APK подписывается debug-ключом |
| `FIREBASE_API_KEY`, `FIREBASE_APP_ID`, `FIREBASE_PROJECT_ID`, `FIREBASE_WEB_CLIENT_ID` | включает реальный Firebase Auth |

## Firebase Auth (бесплатный Spark-план)

1. Создайте проект в [console.firebase.google.com](https://console.firebase.google.com) и добавьте Android-приложение с пакетом `io.netrun.shieldvpn`.
2. **Authentication → Sign-in method**: включите *Email/Password*; для Google включите *Google*, укажите support email и добавьте SHA-1 отпечаток ключа, которым подписан APK
   (`keytool -list -v -keystore shield-release.jks -alias shieldvpn`).
3. **Firestore Database** → создать базу (production mode). Коллекция `users/{uid}` создаётся приложением автоматически, правила можно начать с:

   ```text
   rules_version = '2';
   service cloud.firestore {
     match /databases/{database}/documents {
       match /users/{uid} {
         allow read, write: if request.auth != null && request.auth.uid == uid;
       }
     }
   }
   ```

4. Пропишите ключи в `ShieldVPN/local.properties` (файл в `.gitignore`) или передайте `-P`-параметрами:

   ```properties
   FIREBASE_API_KEY=AIza...
   FIREBASE_APP_ID=1:1234567890:android:abcdef
   FIREBASE_PROJECT_ID=shieldvpn-xxxx
   FIREBASE_WEB_CLIENT_ID=1234567890-xxxx.apps.googleusercontent.com
   ```

5. Пересоберите APK. Признак включённого Firebase — `BuildConfig.FIREBASE_ENABLED == true`;
   без ключей приложение работает в локальном режиме (пароль хранится как SHA-256 в MMKV,
   кнопка Google неактивна, в UI показывается предупреждение).

`google-services.json` не нужен: `FirebaseOptions` собирается из `BuildConfig` в
`AngApplication`, поэтому одни и те же исходники собираются и с Firebase, и без него.

## F-Droid и IzzyOnDroid

- Лицензия — **GPL-3.0** ([`LICENSE`](LICENSE)), проект — форк v2rayNG (credit в описании и README).
- Метаданные для магазинов — в [`metadata/`](metadata) (Fastlane-структура: `en-US`, `ru`, иконка, скриншоты, changelog с именем `versionCode`).
- Пакет `io.netrun.shieldvpn` уникален, display name и иконка отличаются от v2rayNG.
- `android:usesCleartextTraffic` в манифесте не используется; вместо него — `res/xml/network_security_config.xml` с комментарием, зачем разрешён cleartext (локальный прокси и HTTP-подписки).
- Firebase — проприетарная зависимость, но она нужна только для входа по аккаунту; IzzyOnDroid это допускает. Сборка без ключей Firebase работает автономно.
- APK должен быть подписан release-ключом (не debug): задайте секреты `KEYSTORE_*` в GitHub Actions.
- Для IzzyOnDroid достаточно указать в заявке: репозиторий `murshahsinov-bit/vpn-constructor`,
  путь к Fastlane-метаданным `metadata`, пакет `io.netrun.shieldvpn`.

Anti-features для карточки: `NonFreeDep` (Firebase Auth/Firestore, опционально),
`NonFreeNet` не применим — все узлы берутся из публичных подписок.

## Монетизация (тарифы, триал, Stars)

Полное описание — [`MONETIZATION.md`](MONETIZATION.md). Коротко:

- **Тарифы в рублях** — `netrun_worker/plans.py`: 149 / 349 / 990 ₽ за 1 / 3 / 12
  месяцев, эквивалент в звёздах Telegram считается там же.
- **Пробный период** — 3 дня, автоматически при первом входе в приложение или по
  кнопке в боте; учёт по устройству и IP (`netrun_worker/trials.py`).
- **Лицензия** — подписанный токен `SVS1…` (`netrun_worker/licensing.py`).
  Доступ к `/sub/*` — по `?token=<лицензия>`; `?user=` остаётся только как
  миграционный режим (`ALLOW_USER_AUTH=1`).
- **Бот продаж** — `billing_bot/` (Telegram Stars, СБП, карты через WATA,
  крипта; выбор Android/iPhone, выдача ссылки активации). Бот не знает
  `LICENSE_SECRET`: лицензии выдаёт воркер.
- **Приложение** — после входа показывает бейдж «Пробный период · N дн.» или
  «Подписка · N дн.», умеет активировать ссылку из бота и deep link
  `shieldvpn://activate?token=…`.
- **Лендинг** — `site/`: тарифы, выбор устройства, установка; цены подтягиваются
  с воркера (`GET /api/plans`) и деградируют к значениям в HTML.
