# TASKO VPN

TASKO VPN — сервис доступа к интернету с быстрой активацией через Telegram и самодостаточную лицензию `SVS1...`. Активировать доступ можно по ссылке `taskovpn://activate?token=...` (legacy `shieldvpn://activate?token=...` тоже работает) или через 3-дневный триал.

## Архитектура

Проект работает на Cloudflare:

| Компонент | Назначение |
| --- | --- |
| Cloudflare Worker `taskovpn-edge` | API, лицензии, подписки, Telegram-бот, платёжный вебхук |
| Cloudflare D1 `taskovpn-edge` | Пользователи, лицензии, платежи, промокоды, рефералы, аналитика |
| Cloudflare Pages (legacy) / GitHub Pages | Сайт, Mini App и статическая раздача |

Публичные адреса:

- Сайт: `https://murshahsinov-bit.github.io/vpn-constructor/site/`
- Mini App: `https://murshahsinov-bit.github.io/vpn-constructor/site/webapp/`
- Веб-кабинет: `https://murshahsinov-bit.github.io/vpn-constructor/site/portal/`
- API и подписки: `https://taskovpn-edge.tabasaranbusinessman.workers.dev`

Протоколы:

- Android / desktop: `VLESS + XHTTP + Reality` (`/sub/auto.txt`, персонально `/sub/auto_happ.txt`);
- iOS (INCY): `TCP + Reality + Vision` (`/sub/incy.txt`).

Все пользователи получают одинаковый стабильный канал: быстрый доступ, Telegram, видео и рабочий авто-режим.

## Структура

```text
cloudflare/worker.ts           # Worker + бот
cloudflare/migrations/         # Схема D1
site/                          # Сайт и Mini App для Cloudflare Pages
scripts/build_free_snapshot.py # Сборка/проверка пула узлов
scripts/check_text_hygiene.py  # Проверка текста на мусор и бан-слова
ShieldVPN/                     # Android-клиент на базе v2rayNG / Xray-core
tests/                         # Python- и TypeScript-тесты
generated/                     # Снимок узлов и subscribe-файлы
```

## Тарифы и поддержка

Тарифы: 59, 149, 249 и 399 ₽. Оплата: СБП/карты (TASKO VPN), Telegram Stars, CryptoBot. Поддержка: `@taskovpn_help`.

Если что-то не работает — пиши в поддержку. Если купил и передумал — напиши в течение 24 часов, вернём крипту.

## Локальные проверки

```powershell
python -m pytest tests -q
python scripts/check_text_hygiene.py
node --check site/app.js
node --check site/webapp/app.js
node --check site/_worker.js
wrangler deploy --dry-run --config cloudflare/wrangler.toml
```
