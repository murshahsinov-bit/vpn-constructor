# Хостинг бота: Northflank Sandbox

Бот работает на длинном опросе (`getUpdates`), ему нужен только исходящий
интернет и постоянный процесс. Для платёжных вебхуков держится дополнительный
встроенный HTTP-сервер на `WEBHOOK_PORT`, но работоспособность бота от него не
зависит: статус счёта всё равно опрашивается через API провайдера.

## Почему Northflank Sandbox

| Площадка | Бесплатно | Всегда включён | Карта | Вывод |
| --- | --- | --- | --- | --- |
| **Northflank Sandbox** | 2 сервиса, до $20 ресурсов/мес | да, без сна | нужна только для верификации (списывать не будут) | **выбран** |
| Bothost Free | 1 бот, 256 МБ | да | не нужна | **запасной вариант без карты** |
| Netrun Free | 1 проект, сайты спят | сайты — да | не нужна | боты только на Pro ($4.99/мес), 1 проект уже занят воркером |
| Render Free | 1 web-сервис | нет, сон через 15 мин | не нужна | long polling умирает во сне |
| Koyeb Free | 1 сервис | масштабируется в ноль | не нужна | нужен webhook и внешний «будильник» |
| Railway | $5 пробных | да | нужна для продления | быстро кончается |
| Oracle Cloud Always Free | 4 ARM / 24 ГБ | да | нужна для верификации | мощно, но регистрация сложная |
| PythonAnywhere Free | 1 web-app | да, но нет фоновых задач | не нужна | только webhook, переписывать бота |

Итог: **Northflank Sandbox** — вариант, где процесс живёт постоянно и не
требует переписывать бота под webhook. При создании первого сервиса Northflank
просит карту для верификации аккаунта: по словам формы, списаний не будет,
но без карты кнопка «Create service» неактивна. Эту карту вводит владелец
аккаунта — агент платёжные данные не вводит.

Публичный адрес вебхука после создания сервиса Northflank выдаёт сам:
`https://p01--<имя-сервиса>--<id>.code.run`. Для нашего сервиса
`shieldvpn-bot` это `https://p01--shieldvpn-bot--7xmb858nb98p.code.run`,
поэтому WATA-вебхук — `https://p01--shieldvpn-bot--7xmb858nb98p.code.run/webhook/wata`.

## Что уже подготовлено в репозитории

- `billing_bot/Dockerfile` — образ на `python:3.12-slim`, без сторонних
  зависимостей (боту хватает стандартной библиотеки).
- `.dockerignore` — в контекст сборки не попадают APK, `.git`, `.secrets` и
  скачанные референсы, поэтому сборка быстрая.
- Бот не требует `ADMIN_TOKEN`: он подтверждается воркеру тем же `BOT_TOKEN`,
  который подставляет платформа (`POST /api/bot/issue`, заголовок
  `X-Bot-Token`). Секретов в публичном репозитории нет.
- `payments.py` — единый интерфейс `PaymentProvider`: Stars, СБП через
  YooKassa, карты через WATA, USDT/TON через Crypto Pay; SQLite-журнал с
  идемпотентностью.

## Шаг 1. Репозиторий

Репозиторий уже публичный: `github.com/murshahsinov-bit/vpn-constructor`,
ветка `main`. Northflank клонирует его сам, отдельный токен не нужен.

## Шаг 2. Сервис в Northflank

1. Зарегистрируйтесь на <https://app.northflank.com/signup> через GitHub.
   При первом создании сервиса потребуется карта для верификации аккаунта —
   её вводит владелец, списаний по словам формы нет.
2. **Create → Service → Build from repository**.
3. Репозиторий: `murshahsinov-bit/vpn-constructor`, ветка `main`.
4. Build:
   - тип — **Dockerfile**;
   - Dockerfile path — `billing_bot/Dockerfile`;
   - build context — `/` (корень репозитория; Dockerfile сам копирует
     `billing_bot/`).
5. Instance type — самый маленький: боту хватает **128–256 МБ** и 0.1 vCPU.
6. **Environment / Secrets** (значения не попадают в Git):

   | Переменная | Обязательна | Значение |
   | --- | --- | --- |
   | `BOT_TOKEN` | да | токен из @BotFather |
   | `PUBLIC_BASE_URL` | нет | `https://vpn-auth.de1.netrun.io` (это и так дефолт) |
   | `DATA_DIR` | нет | `/app/data` (дефолт в образе) |
   | `ADMIN_TELEGRAM_ID` | нет | ваш числовой id; если пусто — первый `/admin` назначает себя |
   | `ADMIN_TOKEN` | нет | нужен только для ручного `/api/admin/issue`; боту не нужен |
   | `REMINDER_DAYS` | нет | за сколько дней напоминать о продлении |
   | `SUPPORT_URL` | нет | ссылка на поддержку в сообщениях об ошибке |
   | `WEBHOOK_ENABLED` | для вебхуков | `true` |
   | `WEBHOOK_PORT` | нет | `8080`; откройте порт в настройках сервиса |
   | `YOOKASSA_SHOP_ID` | для СБП | Shop ID кабинета YooKassa |
   | `YOOKASSA_SECRET_KEY` | для СБП | Secret Key кабинета YooKassa |
   | `YOOKASSA_RETURN_URL` | нет | `https://t.me/taskovpnbot` |
   | `YOOKASSA_IP_CHECK` | нет | `true`, если сервис на прямом IP без CDN |
   | `CRYPTOBOT_TOKEN` | для крипты | токен приложения из @CryptoBot |
   | `CRYPTO_ASSET` | нет | `USDT` (или `TON`) |
   | `USDT_RUB_RATE`, `TON_RUB_RATE` | нет | резервный курс, если API курса недоступен |
   | `WATA_TOKEN` | для карт | JWT access token терминала WATA (создаётся в личном кабинете) |
   | `WATA_API_URL` | нет | `https://api.wata.pro/api/h2h` |
   | `WATA_PUBLIC_KEY` | нет | PEM публичного ключа; если пусто — бот получит его через API |
   | `WATA_CURRENCY` | нет | `RUB` |
   | `WATA_SUCCESS_URL`, `WATA_FAIL_URL` | нет | страницы возврата, по умолчанию ссылка на бота |
   | `WATA_TERMINAL_ID` | нет | ограничить вебхук конкретным терминалом |
   | `WATA_WEBHOOK_PATH` | нет | `/webhook/wata` |

7. **Deploy**. Первая сборка — 1–3 минуты. В логах должно появиться:

   ```text
   INFO shieldvpn.billing_bot: бот запущен, ожидаю сообщения
   INFO shieldvpn.payments: вебхуки слушаются на 0.0.0.0:8080
   ```

8. Проверка без телефона:

   ```text
   https://api.telegram.org/bot<ТОКЕН>/getMe
   https://api.telegram.org/bot<ТОКЕН>/getWebhookInfo
   ```

   `getMe` → `ok: true`, `getWebhookInfo.url` → пустая строка (бот на опросе).
   Если `getUpdates` в браузере отвечает `409 Conflict` — бот уже слушает, это
   нормально.

## Шаг 3. Подключить бота к лендингу и приложению

После первого успешного запуска задайте адрес бота в воркере:

```powershell
# .secrets/netrun.env — локальный файл, в git не попадает
BOT_URL=https://t.me/taskovpnbot

$env:NETRUN_API_KEY = "nru_…"
C:\Python315\python.exe scripts\netrun_deploy.py --zip netrun-worker.zip `
    --project-id 5849 --env-file .secrets/netrun.env `
    --comment "bot url" --wait 240
```

`/api/plans` начнёт отдавать `bot`, а лендинг и приложение — открывать бота
кнопкой «Купить подписку».

## Webhook-адреса для кабинетов провайдеров

* YooKassa: `https://<домен>/webhook/yookassa` (HTTPS, порт 443 или 8443).
* Crypto Pay: `https://<домен>/webhook/cryptobot/<SHA256(CRYPTOBOT_TOKEN)>`.
  Вычислить можно локально:
  `python -c "import hashlib;print(hashlib.sha256(b'ВАШ_ТОКЕН').hexdigest())"`.
  Бот дополнительно проверяет подпись `crypto-pay-api-signature`.
* WATA: `https://<домен>/webhook/wata` — включите уведомления о транзакциях в
  настройках терминала. Бот проверяет заголовок `X-Signature` (RSA-SHA512
  сырого тела) публичным ключом WATA и переспрашивает статус по `orderId`.
* Telegram Stars: webhook Telegram **не нужен** — бот на long polling и
  получает `successful_payment` вместе с обновлениями.

Если вебхук не настроен или сервис без публичного домена, бот сам спрашивает
статус счёта у YooKassa / WATA / Crypto Pay раз в цикл; задержка выдачи
лицензии — до одного цикла опроса (обычно 25 секунд). WATA ограничивает поиск
транзакций одним запросом в 30 секунд, поэтому бот кэширует ответ и не упирается
в `429`.

## Про сохранность платежей

`DATA_DIR=/app/data` в Sandbox — это слой контейнера, а не том: после
пересборки он пустой. Что это значит:

- уже выданные лицензии остаются валидными (они подписаны воркером, а не
  ботом) — их всегда можно прислать заново кнопкой «Моя подписка»;
- необработанный платёж не теряется: Telegram повторяет апдейт, а бот хранит
  очередь в `pending.json` и выдаёт лицензию, как только воркер ответит;
- при пересборке возможна повторная выдача по старому платежу — это безопасно,
  но выглядит как второе сообщение.

Если нужен настоящий том, он появляется на платных тарифах Northflank
(Volumes) или на Railway ($5 пробных). Для старта Sandbox достаточно.

## Типичные ошибки

| Симптом | Причина | Решение |
| --- | --- | --- |
| `409 Conflict` в логах | запущено два экземпляра с одним токеном | остановите лишний сервис/локальный процесс |
| `401 Unauthorized` | неверный `BOT_TOKEN` | перевыпустите токен в @BotFather и обновите секрет |
| `getWebhookInfo.url` не пустой | когда-то ставили webhook | `https://api.telegram.org/bot<ТОКЕН>/deleteWebhook` |
| Бот молчит после деплоя | контейнер упал на старте | смотрите Logs: чаще всего пустой `BOT_TOKEN` |
| «воркер недоступен» | Netrun Free усыпил сайт | первый запрос будит воркер, бот повторяет сам |
| `401` на вебхуке Crypto Pay | неверный путь или подпись | сверьте SHA256 токена и raw-body HMAC |
| `401` на `/webhook/wata` | нет/бита подпись `X-Signature` | проверьте, что WATA шлёт raw body и актуальный публичный ключ |
| WATA шлёт вебхук, но лицензии нет | сумма/валюта не совпала с заказом или чужой терминал | сверьте тариф и `WATA_TERMINAL_ID` |
| YooKassa шлёт вебхук, но лицензии нет | сумма в вебхуке не совпала с тарифом | проверьте цены в его кабинете и `GET /api/plans` |

## Локальный запуск (для отладки)

```powershell
Get-Content .secrets\bot.env | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
}
C:\Python315\python.exe -m billing_bot.handler
```

В РФ `api.telegram.org` заблокирован: локально бот запускается через любой
рабочий SOCKS/HTTP-прокси (`HTTPS_PROXY=http://127.0.0.1:10808`) или внутри
туннеля ShieldVPN. На Northflank (ЕС/США) прокси не нужен.
