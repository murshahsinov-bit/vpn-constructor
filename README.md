# TASKO VPN

TASKO VPN — сервис защищённого соединения с шифрованием трафика и интеллектуальной маршрутизацией. Доступ предоставляется по самодостаточной лицензии `SVS1…`; активация выполняется по ссылке `taskovpn://activate?token=…` (старый формат `shieldvpn://activate?…` поддерживается для совместимости) или через 3-дневный пробный период.

## Архитектура

Экосистема полностью автономна в Cloudflare:

| Компонент | Назначение |
| --- | --- |
| Cloudflare Worker `taskovpn-edge` | API, лицензии, подписки, Telegram-бот, платёжные вебхуки |
| Cloudflare D1 `taskovpn-edge` | пользователи, лицензии, платежи, промокоды, приглашения, администраторы |
| Cloudflare Pages `taskovpn-sub` | сайт,Mini App и статические подписки |

Публичные адреса:

- сайт и Mini App: `https://taskovpn-sub.pages.dev`
- API и подписки: `https://taskovpn-edge.tabasaranbusinessman.workers.dev`

Протоколы:

- Android / desktop: `VLESS + XHTTP + Reality` (`/sub/auto.txt` и совместимый `/sub/auto_happ.txt`);
- iOS (INCY): `TCP + Reality + Vision` (`/sub/incy.txt`).

Все пользовательские формулировки нейтральны: защищённое соединение, шифрование трафика, стабильный доступ в сеть, интеллектуальная маршрутизация.

## Структура

```
cloudflare/worker.ts          # единый бэкенд и бот на Cloudflare Worker
cloudflare/migrations/        # миграции D1
site/                         # статический сайт и Mini App для Cloudflare Pages
scripts/build_free_snapshot.py# сборщик проверенных узлов
scripts/check_text_hygiene.py # контроль доменов и лексики
ShieldVPN/                    # Android-клиент на базе v2rayNG / Xray-core
tests/                        # Python- и TypeScript-тесты
generated/                    # снимки узлов и резервные subscribe-файлы
```

## Тарифы и документы

Тарифы: 59, 149, 249 и 399 ₽. Лимит одной транзакции — 10 000 ₽. Оплата: карта/СБП (1plat), Telegram Stars, CryptoBot. Поддержка: `@SKPbITb`.

Официальные документы (редакция 02.12.2026, маркер `PlaVER`):

1. Правовая информация — `docs/legal/privacy_policy.md` / `site/legal/privacy.html`
2. Оферта — `docs/legal/terms_of_use.md` / `site/legal/terms.html`
3. Поддержка — `docs/legal/support.md` / `site/legal/support.html`
4. Тарифы — `docs/legal/tariffs.md` / `site/legal/tariffs.html`

## Локальная проверка

```powershell
python -m pytest tests -q
python scripts/check_text_hygiene.py
node --check site/app.js
node --check site/webapp/app.js
node --check site/_worker.js
wrangler deploy --dry-run --config cloudflare/wrangler.toml
```

Сборка Android-клиента (arm64-v8a):

```powershell
cd ShieldVPN
.\gradlew.bat assemblePlaystoreRelease "-PABI_FILTERS=arm64-v8a"
```

JVM unit-тесты:

```powershell
cd ShieldVPN
.\gradlew.bat testPlaystoreDebugUnitTest --tests "com.v2ray.ang.shield.*"
```

## Релизы APK

Актуальный репозиторий релизов: `murshahsinov-bit/tasko-vpn-releases`. Клиент проверяет только HTTPS-адреса Cloudflare (`*.pages.dev`, `*.workers.dev`) и этот репозиторий.

## Безопасность

Секреты, токены, ключи и реальные лицензии `SVS1…` хранятся только в переменных окружения Cloudflare и не попадают в репозиторий, логи или отчёты. Локальные конфиги (`opencode.json`, `.opencode/`, `.secrets/`) и каталоги `github/`, `vendor/` не изменяются.
