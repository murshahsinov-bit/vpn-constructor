# TASKO VPN — Бесплатные узлы (Cloudflare Pages / Docker / Serv00)

Этот документ описывает запуск дополнительных узлов TASKO VPN на бесплатных платформах. Все значения секретов задаются через переменные окружения/Secrets платформы, **не** коммитятся в репозиторий.

## 1) Cloudflare Pages VLESS-воркер (`cloudflare-pages-vless/`)

### Что это
Статический Pages-проект с Advanced Mode `_worker.js` (VLESS-over-WebSocket через `cloudflare:sockets`).

### Переменные окружения (Pages → Settings → Environment variables)
| Переменная | Обязательная | Описание |
|---|---:|---|
| `UUID` | да | UUID клиента VLESS (формат `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`) |
| `PATH` | да | Секретный путь WebSocket, например `/my-secret-path` |
| `PROXY_IPS` | нет | Список резервных IP `host` или `host:port` через запятую/пробел/новую строку. Используются, если прямое соединение с целевым хостом недоступно. |
| `PROXY_IP` | нет | Один резервный IP (альтернатива `PROXY_IPS`) |

### Деплой на `*.pages.dev`
1. Cloudflare Dashboard → Workers & Pages → Create → Pages → Connect to Git.
2. Репозиторий: `murshahsinov-bit/vpn-constructor`, ветка: `main`.
3. Build settings:
   - **Framework preset**: None
   - **Build command**: *(пусто)*
   - **Build output directory**: `cloudflare-pages-vless`
4. После создания проекта откройте Settings → Environment variables и задайте `UUID`, `PATH` (и при необходимости `PROXY_IPS`).
5. Повторите деплой (Deployments → Retry deployment), чтобы переменные применились.
6. Проверка: `https://<project>.pages.dev/<PATH>` без Upgrade должен вернуть `TASKO VPN node endpoint` (200).

### Автоподбор PROXY_IPS
Скрипт `cloudflare-pages-vless/update_proxy_ips.py` собирает кандидатов из открытых публичных списков и проверяет доступность TCP/443:

```bash
python cloudflare-pages-vless/update_proxy_ips.py --output cloudflare-pages-vless/proxy_ips.txt --limit 30
```

Опционально можно задать источники (без секретов):

```bash
# PowerShell
$env:PROXY_IP_SOURCES="https://example.com/list1.txt,https://example.com/list2.txt"
python cloudflare-pages-vless/update_proxy_ips.py --limit 30
```

Полученный список можно вставить в `PROXY_IPS` в настройках Pages. Скрипт не содержит приватных ключей.

### Формат VLESS-ссылки
После деплоя сформируйте ссылку (значения UUID/PATH/домен берите из своей конфигурации):

```text
vless://<UUID>@<project>.pages.dev:443?encryption=none&security=tls&type=ws&host=<project>.pages.dev&path=%2F<PATH>#TASKO-Node
```

Эту ссылку можно добавить в `CUSTOM_FREE_NODES` в edge worker (см. раздел 4).

## 2) Универсальный Docker-узел (`free-node-docker/`)

Легковесный контейнер: Alpine + Xray-core + cloudflared. Локальный Xray слушает VLESS+WS без TLS на `127.0.0.1:8080`.

### Режимы
| `TUNNEL_MODE` | Описание |
|---|---|
| `direct` | Для площадок с готовым HTTPS-доменом (HF Spaces, Koyeb, Render, Codespaces reverse proxy). Внешний TLS терминирует платформа. |
| `argo` | Запускает `cloudflared tunnel --url http://localhost:8080 --no-autoupdate`, парсит временный `*.trycloudflare.com` из логов и регистрирует `vless://` ссылку в edge worker через `POST /api/admin/argo/register` (требует `ADMIN_TOKEN`). |

### Переменные окружения
| Переменная | Обязательная | Описание |
|---|---:|---|
| `UUID` | да | UUID клиента VLESS |
| `WS_PATH` | нет | Путь WebSocket (по умолчанию `/ws`) |
| `PORT` | нет | Локальный порт Xray (по умолчанию `8080`) |
| `TUNNEL_MODE` | нет | `direct` или `argo` (по умолчанию `direct`) |
| `EDGE_REGISTER_URL` | для `argo` | URL регистрации, например `https://taskovpn-edge.<account>.workers.dev/api/admin/argo/register` |
| `ADMIN_TOKEN` | для `argo` | Токен администратора edge worker (передавать только как secret) |
| `PUBLIC_HOST` | для `direct` | Публичный HTTPS-домен платформы, для вывода готовой ссылки в лог |

### Сборка и запуск локально
```bash
docker build -t taskovpn-free-node ./free-node-docker
docker run --rm -e UUID=<UUID> -e WS_PATH=/ws -e TUNNEL_MODE=direct -p 8080:8080 taskovpn-free-node
```

### Режим Argo (временный `trycloudflare.com`)
```bash
docker run --rm \
  -e UUID=<UUID> \
  -e WS_PATH=/ws \
  -e TUNNEL_MODE=argo \
  -e EDGE_REGISTER_URL=https://taskovpn-edge.<account>.workers.dev/api/admin/argo/register \
  -e ADMIN_TOKEN=<ADMIN_TOKEN> \
  taskovpn-free-node
```

Контейнер выведет в лог временный домен и готовую `vless://` ссылку. Ссылка также будет зарегистрирована в edge worker (TTL 6 часов).

## 3) Serv00 / CT8 (FreeBSD shell)

Скрипт `free-node-docker/install_serv00.sh` устанавливает Xray + cloudflared в домашний каталог пользователя, создаёт конфиг и cron для автоподнятия.

```bash
export UUID=<UUID>
export WS_PATH=/ws
export PORT=8080
export TUNNEL_MODE=argo
export EDGE_REGISTER_URL=https://taskovpn-edge.<account>.workers.dev/api/admin/argo/register
export ADMIN_TOKEN=<ADMIN_TOKEN>
sh free-node-docker/install_serv00.sh
```

Скрипт создаёт:
- `~/taskovpn-node/` — бинарники и конфиги
- cron-задачу на проверку процессов Xray/cloudflared

## 4) Edge worker: приоритет узлов

Edge worker (`cloudflare/worker.ts`) формирует подписки с приоритетом:

1. **Собственные/бесплатные узлы**: `CUSTOM_FREE_NODES` + активные `*.trycloudflare.com`, зарегистрированные в D1 (TTL 6 часов).
2. **Узлы из `free_snapshot.json`** (GitHub raw, Cache API TTL 120–300с).
3. **Аварийный резерв**: `CF_VLESS_EMERGENCY_LINKS` / `CF_VLESS_EMERGENCY_LINK`  
   - `/sub/incy.txt`: строго последним профилем `Auto 5`.
   - `/sub/auto_happ.txt`: последним профилем с именем `Резерв · Сеть`.

### Новые переменные edge worker
| Переменная | Тип | Описание |
|---|---|---|
| `CUSTOM_FREE_NODES` | var/secret | Список `vless://` ссылок (CF Pages, HF Spaces, Serv00 и т.д.), разделитель запятая/пробел/новая строка |
| `CF_VLESS_EMERGENCY_LINKS` | var/secret | Аварийные VLESS-ссылки (уже поддерживались) |
| `ADMIN_TOKEN` | secret | Токен для админ-эндпоинтов, включая регистрацию Argo |

### Эндпоинт регистрации Argo
`POST /api/admin/argo/register`  
Заголовок: `X-Admin-Token: <ADMIN_TOKEN>`  
Тело:
```json
{ "link": "vless://<UUID>@<random>.trycloudflare.com:443?encryption=none&security=tls&type=ws&host=<random>.trycloudflare.com&path=%2Fws#Argo" }
```

Ответ 200:
```json
{ "ok": true, "host": "<random>.trycloudflare.com", "expires_at": 177..., "ttl_seconds": 21600 }
```

Ограничения: принимаются только `*.trycloudflare.com` VLESS-ссылки, TTL 6 часов, запись обновляется при повторной регистрации.

## 5) Миграция D1

Новая миграция: `cloudflare/migrations/0003_dynamic_nodes.sql` (таблица `dynamic_nodes`).

Применение:
```bash
npx wrangler d1 migrations apply taskovpn-edge --config cloudflare/wrangler.toml
```