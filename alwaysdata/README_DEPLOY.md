# Развёртывание копий VLESS-WS (для TASKO VPN приоритета/пула)

Этот каталог содержит проверенный сервер `vless-ws.js` (VLESS over WebSocket, без зависимостей), который используется как **приоритетный узел** через переменные окружения:

- `VLESS_UUID` — обязательный UUID (например, тот же, что уже используется в Alwaysdata).
- `WS_PATH` — путь WS, по умолчанию `/ws`.
- `PORT` — порт, который слушает приложение (на PaaS задаётся автоматически).

> ⚠️ **Секреты**: никогда не коммитьте `VLESS_UUID` и не пишите его в логи. Задавайте только через переменные окружения платформы.

---

## Вариант A: Hugging Face Spaces (Docker), порт 7860

1. **Создайте Space**
   - Перейдите на https://huggingface.co/spaces → **Create new Space**.
   - Тип: **Docker**.
   - Имя/видимость — по вашему выбору.

2. **Добавьте файлы в репозиторий Space**
   Скопируйте в корень репозитория Space:
   - `vless-ws.js` (из этого каталога `alwaysdata/vless-ws.js`)
   - `Dockerfile` (из этого каталога `alwaysdata/Dockerfile`)

   Минимальная структура:
   ```
   .
   ├── Dockerfile
   └── vless-ws.js
   ```

3. **Задайте секреты и запустите**
   - В настройках Space → **Variables and secrets** добавьте:
     - `VLESS_UUID` = `<ваш UUID>`
   - Сохраните. Space соберётся и запустится. Приложение слушает `PORT` (HF задаёт его сам; Dockerfile по умолчанию `7860`, при необходимости можно переопределить `PORT`).
   - Проверка здоровья: `https://<ваше-space>.hf.space/health` должна возвращать `ok`.

**Формирование VLESS-ссылки (пример):**
```
vless://<VLESS_UUID>@<ваше-space>.hf.space:443?encryption=none&security=tls&sni=<ваше-space>.hf.space&type=ws&path=%2Fws#TASKO-Priority-HF
```

---

## Вариант B: Koyeb

1. **Создайте сервис**
   - https://app.koyeb.com → **Create App** → **Web Service**.
   - Источник: **Docker** (подключите Git-репозиторий, где лежат `Dockerfile` и `vless-ws.js`, либо используйте “Dockerfile path”).

2. **Настройки сборки/запуска**
   - Dockerfile: укажите путь к `alwaysdata/Dockerfile` (или скопируйте его в корень деплоя как `Dockerfile`).
   - Порт (Port): `7860` (совпадает с `PORT` в Dockerfile).
   - Переменные окружения:
     - `VLESS_UUID` = `<ваш UUID>`
     - (опционально) `WS_PATH=/ws`, `PORT=7860`

3. **Деплой и проверка**
   - Запустите деплой. После старта проверьте `https://<ваш-домен-koyeb>/health`.

**VLESS-ссылка (пример):**
```
vless://<VLESS_UUID>@<ваш-домен-koyeb>:443?encryption=none&security=tls&sni=<ваш-домен-koyeb>&type=ws&path=%2Fws#TASKO-Priority-Koyeb
```

---

## Вариант C: Render (Web Service, Docker)

1. **Создайте Web Service**
   - https://dashboard.render.com → **New +** → **Web Service**.
   - Подключите репозиторий с `Dockerfile` и `vless-ws.js` (или положите их в корень).

2. **Настройки**
   - Environment: **Docker**.
   - Instance type: Free (если доступен).
   - Environment Variables:
     - `VLESS_UUID` = `<ваш UUID>`
   - Dockerfile Path: например `alwaysdata/Dockerfile` (или `Dockerfile`, если в корне).

3. **Деплой и проверка**
   - После деплоя откройте `https://<service>.onrender.com/health`.
   - ⚠️ На бесплатном плане Render сервис может «засыпать»; в этом репозитории есть workflow `uptime-monitor.yml`, который пингует узлы из пула, чтобы уменьшить сон (где это поддерживается платформой).

**VLESS-ссылка (пример):**
```
vless://<VLESS_UUID>@<service>.onrender.com:443?encryption=none&security=tls&sni=<service>.onrender.com&type=ws&path=%2Fws#TASKO-Priority-Render
```

---

## Подключение к TASKO (после получения ссылок)

После того как у вас есть 1+ ссылок `vless://...` (Alwaysdata/HF/Koyeb/Render):

- **Cloudflare Worker (рекомендуется)**: задайте секрет `PRIORITY_VLESS_POOL` (через `wrangler secret put PRIORITY_VLESS_POOL`) со списком ссылок через запятую или перенос строки. Приоритетный выбор внутри пула делается **детерминированно по `user_id`** (hash), чтобы нагрузка распределялась между узлами.
- Для обратной совместимости по-прежнему работает одиночный `PRIORITY_VLESS_LINK` / `ALWAYSDATA_PRIORITY_LINK`.

Пример (локально, не коммитить):
```bash
npx wrangler secret put PRIORITY_VLESS_POOL
# затем вставьте:
# vless://UUID@host1:443?...#A
# vless://UUID@host2:443?...#B
```

Проверка: запрос к `/sub/...` (через официальный клиент) должен отдавать профиль `⚡ Auto · Приоритет`, выбранный стабильно для одного и того же пользователя.
