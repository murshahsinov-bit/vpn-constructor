# Cloudflare Worker — резервный домен

Этот каталог содержит reverse-proxy для публичных эндпоинтов TASKO VPN.
Worker **задеплоен** через Cloudflare Workers Builds и служит резервным публичным доменом.

## Что делает

- Проксирует только безопасные публичные пути: `/`, `/healthz`, `/api/plans`,
  `/api/version`, `/api/license`, `/sub/*`, `/download`, `/styles.css`,
  `/app.js`, `/icon.png`, `/og.png`, `/vendor/*`, `/robots.txt`,
  `/sitemap.xml`, `/static/*`, `/assets/*`, а также `POST /api/trial` и
  `POST /api/activate`.
- Блокирует `/api/admin/*` и `/telegram/webhook` — они должны оставаться только
  на origin-домене Netrun.
- Убирает поддельные forwarding-заголовки и выставляет `Host` origin-сервера.
- Не хранит токены, лицензии и секреты.

## Фактический деплой (2026-11-29)

- Проект Cloudflare: `taskovpn-edge`, аккаунт `Tabasaranbusinessman@gmail.com`.
- Источник: `murshahsinov-bit/vpn-constructor`, ветка `main`, Path `cloudflare`, deploy command `npx wrangler deploy`.
- Публичный URL: `https://taskovpn-edge.tabasaranbusinessman.workers.dev`.
- `ORIGIN_URL` задан в `wrangler.toml` и указывает на `https://vpn-auth.de1.netrun.io`; секретов в Worker нет.
- Проверено после деплоя: `/healthz` → 200, `/api/plans` → 200, `/api/admin` → 404, `/telegram/webhook` → 404.
- Push в `main` автоматически пересобирает Worker.

## Локальная проверка

```powershell
cd cloudflare
npx wrangler dev
curl http://localhost:8787/healthz
curl http://localhost:8787/api/plans
curl -I http://localhost:8787/api/admin
```

Ожидается: первые два — `200`, admin — `404`.

## Повторный деплой / обновление

1. У пользователя должен быть аккаунт Cloudflare с подключённым GitHub-репозиторием.
2. В `wrangler.toml` при необходимости заменить `ORIGIN_URL`.
3. Проще всего сделать push в `main` — Workers Builds пересоберёт проект сам;
   alternatively `npx wrangler deploy` из каталога `cloudflare`.
4. Кастомный домен на free-плане недоступен; workers.dev работает без DNS.
5. Обновить резервные ссылки в клиентах/боте только после проверки `200`.

## Откат

Удалить маршрут/DNS-запись в Cloudflare. Origin в Netrun при этом не меняется.
Локальные файлы можно удалить без влияния на прод.
