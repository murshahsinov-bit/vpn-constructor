# AUDIT_PROGRESS — автономный аудит и усиление ShieldVPN

Ветка: `feat/autonomous-vpn-integration`. В `main/master` коммиты не делаются.
Локальные `opencode.json`, `.opencode/`, `.secrets/`, `.env`, `github/`, `vendor/` в продукт не коммитируются без отдельного решения.

## Этап 0–1. Инфраструктура

- Snapshot-коммит `3d6c9ef chore: snapshot before autonomous integration` создан в новой ветке; локальные настройки не попали в коммит.
- `RUNBOOK.md` создан и закоммичен как `691c549 docs: add autonomous integration runbook`: команды pytest/compileall/node/Gradle/adb/Netrun.
- В `opencode.json` добавлены MCP `sequential-thinking`, `serena`, `android-adb`, `playwright`; модели, правила и существующие MCP не тронуты. Инструменты `sequential-thinking`, `android-adb`, `playwright` зарегистрировались и доступны. Отдельный namespace `serena` не появился — используется `grep/glob/read` как fallback, без перезапуска сессии.
- Базовые проверки ветки до правок: `python -m pytest tests -q` → **247 passed**; `python -m compileall -q billing_bot netrun_worker scripts tests aggregator` → чисто; `node --check site/app.js` → чисто.

## Этап 2. Карта связей

### Общие контракты и точки входа

- `netrun_worker/app.py` — единый источник статики (`/`, `/app.js`, `/styles.css`, `/vendor/*`, `/download`, `/robots.txt`, `/sitemap.xml`, verification-файлы) и API. Сайт не имеет своего package.json; QR-кодировщик встроен в `site/app.js` и дублируется в `site/vendor/qrcode.min.js` (не используется в рантайме).
- Лицензия: `netrun_worker/licensing.py` → `SVS1.<payload>.<HMAC>`; подпись только воркере (`LICENSE_SECRET`), бот только запрашивает выдачу. `/api/activate`, `/api/license`, `/api/trial` отдают `_activation_payload()` (`valid, token, plan, device, expires_on, days_left, trial, subscription_url, ios_url`); Android `ShieldLicense.kt`, сайт `site/app.js` и бот `billing_bot/worker_client.py` потребляют это же поле.
- Прайс-лист: `netrun_worker/plans.py` (`m1/m3/m6/m12`, `STAR_RUB_RATE` 1.75) → `/api/plans` → сайт `renderPlans()`, бот `WorkerClient.plans()`, fallback `billing_bot/handler.py::FALLBACK_PLANS` (дубликат, может расходиться при env-оверрайде).
- Триал: `POST /api/trial` → `TrialLedger.claim(device_id, _remote_ip_key(), ttl)`; лимит IP 5/день. **Исправлено:** `_remote_ip_key()` теперь доверяет `X-Forwarded-For` только от loopback/private/link-local `remote_addr` (trusted-proxy gate).
- Подписки: `/sub/auto_happ.txt` (Android TASKO APK), `/sub/incy.txt` (INCY Android/iOS, пять профилей `Auto 1..5`), `/sub/happ_auto.txt`, `/sub/whitelist*`, `/sub/mobile.txt`, `/sub/webrtc.txt` (инструкция, не прокси). Все защищены `?token=` → `_authorize_request()`; трансформация `_serve_asset()` → `ru_bypass.harden_feed()` + `naming.prettify_subscription()` + subscribe headers.
- Кабинет сайта: `billing_bot/handler.py::_site_auth()` и `netrun_worker/app.py::_verify_site_auth()` используют одну HMAC-формулу `taskovpn-site|<LICENSE_SECRET|BOT_TOKEN|bot.token>`; контракт дублирован, нужно синхронизировать обе стороны.
- Вебхуки оплат `/webhook/platega/card`, `/webhook/yookassa`, `/webhook/sbp`, `/webhook/cryptobot/*` и Telegram `/telegram/webhook` обрабатываются воркером; бот имеет и собственный `billing_bot/payments.py`. Живой путь — встроенный воркер (`netrun_worker/telegram_bot.py`), отдельный `billing_bot/main.py` — альтернативный entrypoint.
- Fallback-хосты приложения `ShieldConfig.PANEL_FALLBACK_HOSTS` и бота `handler.py::WORKER_FALLBACK_URLS` — одинаковые 4 алиаса; CORS-разрешённые origin тоже эти 4 + канонический.
- MTProto: `/api/telegram/proxies` (5 публичных источников, кэш TTL, dedupe) используется `ShieldTelegram.kt`; картинка/ссылки бота берутся из `/api/plans`.
- Android-цепочка: `taskovpn://activate` → `ShieldActivity` → `ShieldVpnController.activateLicense()` → `ShieldLicense.activate()` → `POST /api/activate` → MMKV → `ShieldRepository.ensureSubscription()` → `/sub/auto_happ.txt` → `AngConfigManager.updateConfigViaSub()` → `CoreConfigManager` + `CoreOutboundBuilder` → Xray-core. `aggregator/run.py` не участвует в лицензионной цепочке напрямую — он готовит файлы подписок для воркера.

### Уязвимости/дубли и статус исправлений

| # | Находка | Статус |
|---|---|---|
| 1 | `_claim_admin()` — первый `/admin` сам себя назначал админом при пустом `ADMIN_TELEGRAM_ID` | **ИСПРАВЛЕНО:** только при явном `ALLOW_FIRST_ADMIN_CLAIM=1`; добавлены 2 regression-теста |
| 2 | `_remote_ip_key()` доверял клиентскому `X-Forwarded-For` (обход лимита триала) | **ИСПРАВЛЕНО:** trusted-proxy gate + 2 теста (spoof/trusted) |
| 3 | CORS `Access-Control-Allow-Origin: *` на `/api/*`, OPTIONS 204 на любые пути | **ИСПРАВЛЕНО:** allowlist origin, `Vary: Origin`, 403 на preflight с неизвестного origin, 204 только для разрешённых |
| 4 | Логирование полного subscription URL с токеном (`AngConfigManager.kt:515`) | **ИСПРАВЛЕНО:** `redactedSubscriptionUrl()` заменяет `token=…` на `REDACTED` |
| 5 | Логирование полного Xray-конфига (`CoreServiceManager.kt:135`) | **ИСПРАВЛЕНО:** логируется только длина конфига |
| 6 | `billing_bot/Dockerfile` запускал бота от root | **ИСПРАВЛЕНО:** добавлены `USER bot`, `adduser/addgroup`, `chown -R bot:bot /app` |
| 7 | Мёртвые `build_incy_subscription()`, `get_auto_json()` в `app.py` | **ИСПРАВЛЕНО:** удалены |
| 8 | Дубли фрагментов (`app.py:422–431` vs `aggregator/formatter/to_txt.py:43–63`), `FALLBACK_PLANS`, QR | Оставлены как документированный technical debt — правка рискует изменить поведение подписок/оплат |
| 9 | `/sub/webrtc.txt` — экспериментальная инструкция, не рабочая подписка | Оставлен как docs-only |
| 10 | Refund/cancel не отзывает уже выданную лицензию (bearer-токен) | Документировано как архитектурное ограничение; отзыв потребует revoke-листа в `verify_license()` |
| 11 | YooKassa IP-check доверяет клиентским заголовкам в worker-режиме | Не критично (основная проверка — повторный запрос к API провайдера); рекомендован trusted-proxy gate аналитически |
| 12 | Stars-платеж без pending-строки выдаёт лицензию без проверки суммы | Неremote-forgery (webhook secret), но рекомендуется добавить сумму в payload |
| 13 | Doc drift в `PROJECT_STATE.txt`, `MONETIZATION.md`, `DEPLOY_*.md` (цены, STAR rate, package name, APK name, deployment model) | Зафиксировано; обновление больших исторических логов не входит в scope точечного аудита |

## Этап 3. Vendor-репозитории (READ-ONLY)

| Репозиторий | Язык/стек | Что делает | Решение |
|---|---|---|---|
| `lilendian0x00/xray-knife` (`vendor/xray-knife`) | Go CLI + web UI, SQLite | Управление/парсинг/тест VLESS, VMess, Trojan, SS, Hysteria2 и MTProto, поиск быстрых нод, ротация | Источник идей и отдельный DEV/CLI-чекер; в лицензионную цепочку не встраивать |
| `arozzy/xray-checker` | — | Запрошенный репозиторий больше не существует (`Repository not found`) | Заменён ближайшим поддерживаемым `kutovoys/xray-checker` |
| `kutovoys/xray-checker` (`vendor/xray-checker`) | Go, Prometheus, REST, Docker | Мониторинг доступности VLESS/VMess/Trojan/SS через Xray-core, метрики, статус-страница | Идеи для отдельного фонового мониторинга; не в цепочке выдачи лицензий |
| `hufrea/byedpi` (`vendor/byedpi`) | C, локальный SOCKS-прокси | DPI-obfuscation (`--disorder`, `--fake`, `--tlsrec`) | Только опциональный ручной режим, не автозамена Xray |
| `romanvht/ByeByeDPI` (`vendor/ByeByeDPI`) | Android, Java/Kotlin + нативный ByeDPI | Android-обёртка, VPN-режим только для перенаправления трафика, без шифрования | Идея для опционального ручного DPI; в стабильный Xray-туннель не вмешиваться |

Парсеры подписок не клонировались: есть `aggregator/run.py` и `/sub/*`. Остальные репозитории (zapret, sing-box, amneziawg-go, Outline, Headscale) не клонировались.

## Этап 4. Решение по интеграции

- Чекер конфигов: отдельный CLI/фоновый инструмент, который не участвует в выдаче/продлении лицензий и не меняет клиентский VLESS+XHTTP+Reality поток. Безопасное место — `aggregator/health/` или отдельный CLI в `scripts/`; запрещено вызывать из `/api/activate`, `/api/license`, `/api/trial`, `ShieldLicense`, `ShieldRepository.ensureSubscription()`.
- ByeDPI: только опциональный ручной режим, не автозамена Xray (удалялся из-за зацикливания с YouTube-маршрутизацией). В основной поток не встроено.
- Парсеры подписок: не добавлять — достаточно существующих `aggregator/run.py` и `/sub/*`.
- MTProto-агрегатор уже реализован в `/api/telegram/proxies`; xray-knife используется только как справочник.

## Этап 5. Аудит по модулям (результаты)

### Модуль 1 — воркер/агрегатор

- 3 READ-ONLY explore-субагента отчитались (воркер/сайт, бот/платежи, Android/агрегатор).
- Исправлено в `netrun_worker/app.py`: trusted-proxy gate для XFF, allowlist CORS с `Vary: Origin` и 403 на preflight, удалены 2 мёртвые функции.
- Добавлены regression-тесты в `tests/test_worker_sales.py` (CORS/OPTIONS + 2 XFF-теста).
- Проверки: `python -m pytest tests -q` → **249 passed** (было 247, +2 новых); `python -m compileall`, `node --check` — чисто.

### Модуль 2 — бот

- Исправлен `_claim_admin()` (opt-in `ALLOW_FIRST_ADMIN_CLAIM`), `billing_bot/Dockerfile` (USER bot).
- Обновлён тест админ-панели + добавлены 2 regression-теста (`tests/test_billing_bot.py`).
- Проверка: `python -m pytest tests/test_billing_bot.py -q` → **68 passed**.

### Модуль 3 — Android

- Исправлено логирование токена подписки (`AngConfigManager.kt`) и полного конфига (`CoreServiceManager.kt`).
- Проверки: JVM `testPlaystoreDebugUnitTest --tests "com.v2ray.ang.shield.*"` → **BUILD SUCCESSFUL**; release `assemblePlaystoreRelease -PABI_FILTERS=arm64-v8a` → **BUILD SUCCESSFUL**; APK скопирован в `assets/TaskoVPN.apk` (31 958 991 byte).

### Модуль 4 — чекер/опциональный DPI

- Отдельный код не встраивался по решению Этапа 4. Vendor-репозитории остаются READ-ONLY в `vendor/`.

## Этап 6. QA на устройствах

- `tools.adb.adb_devices()` → `[]`; `tools.mobile.mobile_list_available_devices()` → пусто (нет локального устройства/эмулятора).
- Эмулятор не запущен и не видим; удалённый облачный девайс без согласия пользователя не резервировался.
- Блокер зафиксирован честно: сценарии активации/trial/VPN/подписки/Telegram/настроек на эмуляторе и Redmi A5 в этом цикле НЕ прогонялись. Ранее (до цикла) на реальном Redmi A5 VPN был подтверждён (`VPN CONNECTED extra: VPN:io.netrun.taskovpn`, `tun0 10.10.14.1/30`, DNS `1.1.1.1`, без FATAL).
- Опциональный DPI-режим в код не добавлялся — проверять нечего.

## Этап 7. Итог

### Инструменты и MCP

- Использованы MCP: `sequential-thinking` (планирование этапов 2/4/QA-блокера), `adb`, `android-adb`, `mobile`, `browse`, `netrun`, `git`, `context7` (по необходимости), Playwright драйвер `browse`. В `opencode.json` добавлены `sequential-thinking`, `serena`, `android-adb`, `playwright`. Отдельный `serena`-namespace не зарегистрировался — использованы `grep/glob/read` и READ-ONLY explore-субагенты.
- 3 READ-ONLY explore-субагента (воркер/сайт, бот/платежи, Android/агрегатор) +sequential_thinking + targeted edits.

### Клонированные репозитории и что встроено

- Клонировано в `vendor/` (READ-ONLY, не коммитится): `xray-knife`, `kutovoys/xray-checker` (замена несуществующего `arozzy/xray-checker`), `byedpi`, `ByeByeDPI`.
- В продукт НЕ встроен ни один vendor-репозиторий: чекер — отдельный инструмент (решение этапа 4), ByeDPI — только опциональный ручной режим (в код не добавлялся), парсеры подписок не добавлялись.

### Убрано дублей/мёртвого кода

- Удалены 2 мёртвые функции (`build_incy_subscription()`, `get_auto_json()`).
- Устранено 2 дублирующих/утекающих логирования (токен подписки, полный Xray-конфиг).
- Документировано (без рискованной правки) ещё ~6 дублей: FALLBACK_PLANS, QR, fragment constants, HMAC site-auth, brand constants, webrtc docs-only.

### Исправленные баги (7)

1. `_claim_admin()` — произвольный пользователь становился админом (HIGH) → opt-in.
2. `X-Forwarded-For` trust в лимите триала (HIGH) → trusted-proxy gate.
3. CORS `*` на `/api/*` + OPTIONS на любые пути (MED/HIGH) → allowlist + Vary + 403/204.
4. Утечка токена лицензии в Android-логах → redaction.
5. Утечка полного Xray-конфига в логах → только длина.
6. Бот в Docker запускался от root → USER bot.
7. Мёртвые функции в воркере → удалены.

### QA эмулятор/телефон

- Эмулятор: недоступен (`adb devices` пусто, `mobile` не видит устройств). Сценарии не прогонялись.
- Redmi A5 `9b010059305331323800b48455645c`: в этой сессии не подключён; удалённый девайс без согласия не резервировался. Ранее VPN подтверждён (tun0, 10.10.14.1/30).
- Честно: требование шага 6 выполнено в части фиксации блокера; реального E2E в этой сессии нет.

### Проверки ветки перед слиянием

```powershell
git status -s
git log --oneline -5
python -m pytest tests -q
python -m compileall -q billing_bot netrun_worker scripts tests aggregator
node --check site/app.js
cd ShieldVPN; $env:JAVA_HOME='C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot'
.\gradlew.bat :app:testPlaystoreDebugUnitTest --tests "com.v2ray.ang.shield.*" --no-daemon
.\gradlew.bat assemblePlaystoreRelease "-PABI_FILTERS=arm64-v8a" --no-daemon
```

### Ограничения

- НЕ выполнялись push/deploy в Netrun и GitHub (требуется явное согласие на real-world эффект).
- Локальные `opencode.json`, `.opencode/`, `vendor/`, `.secrets/`, `.env` в коммит не добавлялись.


## Этап 6. Реализация 15 пунктов аудита (2026-11-29)

| # | Пункт | Статус |
|---|---|---|
| 1 | Секреты Netrun | **Готово:** 19 ключей восстановлены, `/api/plans` и бот работают |
| 2 | Шифрование бэкапов | **Готово:** PBKDF2 + HMAC-keystream из `LICENSE_SECRET`, legacy plaintext принимается |
| 3 | HWID/IP软 лимит | **Готово:** до 3 уникальных `(IP, User-Agent)` в день только при `HWID_ENFORCE_SUBS=true` |
| 4 | Keep-alive и проверка оплаты | **Готово:** workflow каждые 10 минут; кнопка проверки и periodic reconcile ottзывают refunded |
| 5 | Cloudflare Worker | **Задеплоен:** `taskovpn-edge.tabasaranbusinessman.workers.dev`, GitHub Builds из `cloudflare/`, публичные роуты проверены, админ/webhook закрыты |
| 6 | Шарды nodes_backup_1..5 | **Готово:** генерация в Actions + выбор по `device_id` в Android |
| 7 | Перестановка топ-30 по токену | **Готово:** детерминированная сортировка для text/JSON/operator feed |
| 8 | Xray HTTP-проверка в CI | **Готово:** xray-knife `--check-preset google`, fallback на TLS-only |
| 9 | brutalUp/brutalDown для TCP | **Честно ограничено:** brutal работает только для QUIC/Hysteria2; основной VLESS+XHTTP/TCP не имеет встроенного шейпера — скорость зависит от узла и сети, обещаний «brutal на TCP» нет |
| 10 | Watchdog hot-swap | **Готово:** `reloadCoreWithServer()` меняет узел без сноса `tun0`; полный reconnect — fallback |
| 11 | Оператор по IP/ASN | **Готово:** `/api/operator` + `detectByNetwork()`; SIM-разрешение осталось fallback |
| 12 | UI/instrumentation тесты | **Частично:** JVM-покрытие state/helper'ов есть; реальные UI/instrumentation-тесты отложены без устройства |
| 13 | Боевой WATA | **Заблокировано:** нужны JWT/ключ терминала и тестовый платёж 1 RUB |
| 14 | Stars/revoke по tg_id | **Готово:** Stars сохраняет `license_token`; `/admin revoke <токен|tg_id>` работает |
| 15 | `/sub/incy.txt` топ-5 | **Готово:** ровно `Auto 1..Auto 5`, первый — под оператора |
