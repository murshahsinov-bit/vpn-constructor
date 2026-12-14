# TASKO Frankenstein — интеграция (Cloudflare Worker + D1 + Android)

Этот документ фиксирует, как открытые референсы из `vendor/tasko/*` адаптированы под текущий стек TASKO VPN (Cloudflare Worker + D1 + Pages + Android), без Docker.

## Структура

```text
vendor/tasko/
  control/           # Kand / Flirexa / Mistgate (референсы) -> tasko-control (адаптер)
  client-android/    # Flux / OpenFlux (референсы)           -> ShieldVPN (tasko-client-android)
  filter-knowledge/     # zapret2-mcp (референс)                -> tasko-filter-knowledge (адаптер)
  portal/            # Orion / mohajer / my-remnawave        -> site/portal + site/webapp
  reseller/          # Shopvpn (референс)                    -> tasko-reseller (D1/Worker)
```

`vendor/` не коммитится (в `.gitignore`).

## Что откуда взято и как переименовано

| TASKO модуль | Источник (vendor) | Что взято | Где в TASKO |
|---|---|---|---|
| `tasko-control` | Flirexa (основа), Kand Panel, Mistgate (референсы) | Модель control-plane: пользователи/подписки/ноды/выдача ссылок; API-контракты; идея единой подписки | `cloudflare/worker.ts` (существующий control API), `cloudflare/migrations/0013_tasko_control_reseller.sql` (`control_integrations`), `docs/tasko-control-integration.md` |
| `tasko-client-android` | Flux / OpenFluxAndroid / flux-v2app (референсы), текущий ShieldVPN (основа) | White-label клиент, импорт подписки, Android UX/сборка | `ShieldVPN/` (package `io.netrun.taskovpn`, имя TASKO VPN), `.github/workflows/build-android.yml` |
| `tasko-filter-knowledge` | zapret2-mcp | Идея базы стратегий anti-filter + подбор пресета; нормализация результата сканирования | `shared/filter_presets.json` (канон), `scripts/tasko_filter_scan.py`, Worker endpoints `/api/filter/presets`, `/api/filter/report`, D1 `filter_reports` |
| `tasko-portal` | Orion (основа), my-remnawave, mohajer (референсы) | Портал подписки/личный кабинет: статус, срок, ссылка, QR, инструкции | `site/portal/index.html` (TASKO-бренд, без Remnawave), Mini App `site/webapp/` |
| `tasko-reseller` | Shopvpn | Модель тенантов/реселлеров и выдачи через API | D1 `reseller_tenants`/`reseller_issues`, Worker endpoints `/api/reseller/tenants`, `/api/reseller/tenants/:id/issue` |

## Переименование / white-label

- Пользовательский бренд: **TASKO VPN** (без Kand/Flirexa/Mistgate/Flux/Orion/Shopvpn/Remnawave в UI/ответах).
- Android: `applicationId` / пакет `io.netrun.taskovpn`, имя TASKO VPN (существующий `ShieldVPN`).
- Портал: `site/portal/index.html` — только TASKO VPN.
- filter/Control/Reseller API ответы содержат `tasko-*` идентификаторы.

## API-контракты (адаптеры)

### filter (tasko-filter-knowledge)
- `GET /api/filter/presets` — возвращает актуальные anti-filter пресеты (D1 override при наличии, иначе канон).
- `POST /api/filter/report` (admin: `X-Admin-Token`) — сохраняет пресет/результат сканирования (`region`, `preset`).
- CLI: `python scripts/tasko_filter_scan.py --blockcheckw-out out.txt --region RU --post` (читает `TASKO_API_BASE`, `TASKO_ADMIN_TOKEN` из env).

### Reseller (tasko-reseller)
- `GET /api/reseller/tenants` (admin) — список тенантов.
- `POST /api/reseller/tenants` (admin) — создать тенанта `{name, contact?, id?}`.
- `POST /api/reseller/tenants/:id/issue` (admin) — выдать лицензию `{plan, days, user_id?}` → возвращает `token`, `subscription_url`, `expires_at`.

### Control plane (tasko-control)
- Основной control plane уже реализован в Worker/D1 (`/api/admin/*`, `/api/bot/*`, `/api/license`, `/sub/*`).
- Внешняя панель (Flirexa/Kand/Mistgate) подключается как интеграция через `control_integrations` (D1) и существующие admin/bot API; см. `docs/tasko-control-integration.md`.

## Подписки / INCY

- Канонический feed: `/sub/incy.txt?token=<SVS1...>` (5 профилей, порядок фиксирован).
- Статический fallback: `sub/incy.txt` (генерируется `scripts/build_static_incy_feed.py`).
- `PRIORITY_VLESS_LINK` / `ALWAYSDATA_PRIORITY_LINK` ставят приоритетный узел первым (Auto · Приоритет) в worker и статическом генераторе.

## Деплой (текущий стек)

1. D1 миграция: `npx wrangler d1 migrations apply taskovpn-edge --remote --config cloudflare/wrangler.toml` (при необходимости).
2. Worker: `npx wrangler deploy --config cloudflare/wrangler.toml`.
3. Pages: `npx wrangler pages deploy site --project-name taskovpn-sub --branch main`.

## Проверки

- `python scripts/check_text_hygiene.py`
- `python -m pytest tests -q`
- `node --experimental-strip-types tests/cf_worker_stage2_check.ts`
- Android: `cd ShieldVPN; .\gradlew.bat :app:testPlaystoreDebugUnitTest --tests "com.v2ray.ang.shield.*"`

## Ограничения / честные заметки

- Docker Desktop не требуется и не использовался; docker compose не запускался. Внешние панели подняты как референсы в `vendor/`, а рабочая интеграция сделана в Cloudflare Worker + D1 + Pages.
- `PRIORITY_VLESS_LINK` должен быть добавлен в GitHub Secrets репозитория (workflow уже передаёт его в генератор snapshot/feed). Значение секрета здесь не хранится.
- VIP 4 family m12 (3650 days) не трогались; `sub/` файлы не удалялись.
