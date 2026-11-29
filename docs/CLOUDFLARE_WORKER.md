# Cloudflare Worker — резервный домен (только код)

Этот каталог содержит готовый reverse-proxy для публичных эндпоинтов TASKO VPN.
Он **не задеплоен**: для создания аккаунта/зоны/маршрута нужно отдельное разрешение пользователя.

## Что делает

- Проксирует только безопасные публичные пути: `/`, `/healthz`, `/api/plans`,
  `/api/version`, `/api/license`, `/sub/*`, `/download`, `/robots.txt`,
  `/sitemap.xml`, `/static/*`, `/assets/*`, а также `POST /api/trial` и
  `POST /api/activate`.
- Блокирует `/api/admin/*` и `/telegram/webhook` — они должны оставаться только
  на origin-домене Netrun.
- Убирает поддельные forwarding-заголовки и выставляет `Host` origin-сервера.
- Не хранит токены, лицензии и секреты.

## Локальная проверка

```powershell
cd cloudflare
npx wrangler dev
curl http://localhost:8787/healthz
curl http://localhost:8787/api/plans
curl -I http://localhost:8787/api/admin
```

Ожидается: первые два — `200`, admin — `404`.

## Деплой (только после отдельного подтверждения)

1. У пользователя должен быть аккаунт Cloudflare и доступ к DNS-зоне.
2. В `wrangler.toml` при необходимости заменить `ORIGIN_URL`.
3. Выполнить `npx wrangler deploy` из каталога `cloudflare`.
4. Добавить DNS-запись резервного домена на полученный Worker-route.
5. Обновить резервные ссылки в клиентах/боте только после проверки `200`.

## Откат

Удалить маршрут/DNS-запись в Cloudflare. Origin в Netrun при этом не меняется.
Локальные файлы можно удалить без влияния на прод.
