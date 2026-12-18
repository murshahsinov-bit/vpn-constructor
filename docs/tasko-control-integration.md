# tasko-control — интеграция (адаптация под Cloudflare Worker + D1)

## Выбранная основа

Основа: **Flirexa** (есть админ/клиентский портал/биллинг/мульти-сервер). Референсы: Kand Panel, Mistgate.
Исходники референсов: `vendor/tasko/control/{flirexa,kand-panel,mistgate}` (не коммитятся).

## Почему адаптация, а не docker compose

Docker Desktop на машине отсутствует, а прод-стек TASKO уже работает на Cloudflare Worker + D1 + Pages. Поэтому control-plane перенесён как адаптер в существующий Worker/D1.

## Маппинг сущностей

| control-plane сущность | TASKO (D1/Worker) |
|---|---|
| User / client | `bot_users`, `site_users` |
| Subscription / license | `bot_licenses` (SVS1 token), `/api/license`, `/api/activate` |
| Plan / billing | `cloudflare/src/plans.ts`, `/api/plans`, TASKO VPN (`/api/pay/create`, webhooks) |
| Node / health | `dynamic_nodes`, `node_reports`, snapshot builder `scripts/build_free_snapshot.py` |
| Subscription feed (INCY) | `/sub/incy.txt?token=...`, `/sub/auto_happ.txt?token=...`, static `sub/incy.txt` |
| Reseller / tenant | `reseller_tenants`, `reseller_issues` (migration 0013) |
| External panel link | `control_integrations` (migration 0013) |

## API (TASKO)

- Admin: `GET /api/admin/stats`, `GET /api/admin/ping`, `POST /api/admin/issue`, `POST /api/admin/revoke`, `POST /api/admin/broadcast`, `POST /api/admin/promo`
- Bot/internal: `/api/bot/issue`, `/api/bot/revoke`, `/api/bot/sync-*`, `/api/bot/kv`
- License: `GET /api/license?token=SVS1...`, `POST /api/activate`
- Subscription: `GET /sub/incy.txt?token=SVS1...` (основной), `/sub/auto_happ.txt?token=SVS1...`, `/sub/<token>`
- filter presets: `GET /api/filter/presets`, `POST /api/filter/report` (admin)
- Reseller: `GET/POST /api/reseller/tenants`, `POST /api/reseller/tenants/:id/issue` (admin)

## Формат подписки

5 профилей (фиксированный порядок):
1. ⚡ Auto (Быстрый доступ)
2. ✈️ Только Telegram
3. 🛡️ Режим строгой сети
4. 🐢 Резервный путь (Стабильный)
5. 🚀 Прямой доступ (RU + ИИ)

## Порты/схема (референс из vendor)

- Flirexa: FastAPI/uvicorn (обычно 8000) + Postgres/Redis в docker-compose; auth/users/subscriptions/billing в `src/`.
- Kand: panel+agent, mTLS/JWT, Xray-core.
- Mistgate: единый бинарник + агент, SQLite.

В TASKO прод-эквивалент: HTTPS 443 (Cloudflare), D1 (SQLite), без выделенных портов/VM.

## Минимальный сценарий подключения внешней панели

1. Создать запись в `control_integrations` (kind/base_url/status/config_json).
2. Использовать admin token (`X-Admin-Token`) для выдачи/отзыва лицензий через `/api/admin/issue` и `/api/admin/revoke`.
3. Раздавать пользователю только `subscription_url` (`/sub/incy.txt?token=...`).
