# Деплой VLESS-WS (TASKO VPN приоритет/резерв)

Этот Docker-образ запускает `alwaysdata/vless-ws.js` (VLESS over WebSocket, без npm-зависимостей) на бесплатных PaaS.

## Переменные окружения
- `VLESS_UUID` — обязательный UUID (секрет, не коммитить).
- `PORT` — порт (платформа задаёт сама; по умолчанию 7860 для HF Spaces).
- `WS_PATH` — путь WS, по умолчанию `/ws`.

Проверка после деплоя: `https://<host>/health` должен вернуть `ok`.

---

## Вариант A: Hugging Face Spaces (Docker, порт 7860)
1. Создать Space: https://huggingface.co/spaces → **Create new Space** → SDK **Docker** (Public/Private по желанию).
2. Загрузить в корень Space файлы: `alwaysdata/Dockerfile` (как `Dockerfile`) и `alwaysdata/vless-ws.js` (как `vless-ws.js`).
3. В **Settings → Variables and secrets** добавить Secret `VLESS_UUID=<ваш UUID>`. Запустить/дождаться билда. Проверить `https://<space>.hf.space/health`.

VLESS-ссылка (шаблон):  
`vless://<VLESS_UUID>@<space>.hf.space:443?encryption=none&security=tls&sni=<space>.hf.space&type=ws&host=<space>.hf.space&path=%2Fws#TASKO-Priority-HF`

## Вариант B: Koyeb (Docker)
1. https://app.koyeb.com → **Create App** → Web Service → Docker (из GitHub-репо с Dockerfile).
2. Dockerfile path: `alwaysdata/Dockerfile`. Env: `VLESS_UUID=<ваш UUID>` (и при необходимости `PORT` задаст платформа).
3. После деплоя проверить `https://<app>.koyeb.app/health`.

## Вариант C: Render (Docker Web Service)
1. https://dashboard.render.com → **New +** → **Web Service** → подключить репо.
2. Environment: Docker, Dockerfile Path: `alwaysdata/Dockerfile`. Env: `VLESS_UUID=<ваш UUID>`.
3. Проверить `https://<service>.onrender.com/health`.

## Подключение к TASKO
После получения рабочего `vless://...` добавить его в Cloudflare Worker secret `PRIORITY_VLESS_POOL` (несколько ссылок через запятую/новую строку) — worker распределит пользователей детерминированно по пулу. (Значение секрета не логировать.)