# ShieldVPN Billing Bot

Телеграм-бот продаж: пробный период, четыре способа оплаты и мгновенная выдача
лицензии. Бот не хранит тарифы у себя — берёт их из воркера
(`GET /api/plans`), поэтому цены в боте, на сайте и в приложении не расходятся.

## Что умеет

| Кнопка / команда | Что происходит |
| --- | --- |
| `/start` | меню: «Пробный период», «Купить подписку», «Моя подписка», «Как подключиться», «Кабинет», «Промокод», «Поддержка»; статус активной подписки — сразу в тексте |
| «Пробный период» | выбор Android/iPhone → `POST /api/trial` → ссылка активации |
| «Купить подписку» | устройство → тариф → **СБП / карта / крипта / звёзды** → лицензия; в карточке тарифа есть цена за день |
| «Моя подписка» | повторно присылает ссылку и проверяет срок через `/api/license`; показывает тариф и дату выдачи |
| «🛡 ShieldVPN (APK)» / «🌐 Incy» | Android: бот присылает APK файлом (`sendDocument`) или даёт подписку для Incy с предупреждением |
| iPhone | сразу ссылка подписки для INCY + альтернатива Happ |
| «👤 Кабинет» | статус, число оплат и приглашений, активный промокод, ссылка для друзей |
| «🎟 Промокод» / `/promo CODE` | скидка 1–90 % на все тарифы и до +365 дней бонуса; код одноразовый для пользователя |
| «👥 Приглашения» | `/start ref<telegram_id>` привязывает пригласившего; за первого оплаченного друга он получает +3 дня к следующей лицензии |
| «🧾 История платежей» | последние 10 оплат с дедупликацией по провайдеру/тарифу/времени |
| напоминание | за 3 дня до конца подписки и после её истечения — один раз на дату |
| текст со ссылкой `SVS1…` | проверяет лицензию и объясняет, как подключиться |
| `/renew`, `/cabinet`, `/history`, `/referral` | быстрые алиасы для продления и кабинета |
| `/admin` | панель: сводка, платежи, рассылка, мастер выдачи, промокоды, бэкап, проверка воркера |

Лицензия — самодостаточный токен `SVS1.<payload>.<подпись>`: бот не хранит
секрет подписи, а получает готовую лицензию у воркера. Если у бота есть
`ADMIN_TOKEN`, он ходит в `POST /api/admin/issue` с `X-Admin-Token`; если нет —
в `POST /api/bot/issue` с `X-Bot-Token: <BOT_TOKEN>`.

## Платёжные провайдеры

Единый интерфейс `PaymentProvider` (`create_payment()` + `handle_webhook()`)
реализован в `payments.py`:

| Провайдер | Что нужно | Вебхук | Проверка |
| --- | --- | --- | --- |
| `StarsProvider` | ничего, включён всегда | апдейт `successful_payment` | `telegram_payment_charge_id`, сумма по тарифу |
| `SBPProvider` | `YOOKASSA_SHOP_ID`, `YOOKASSA_SECRET_KEY` | `POST /webhook/yookassa` | статус и сумма переспрашиваются у API; опционально IP-фильтр |
| `CryptoProvider` | `CRYPTOBOT_TOKEN` | `POST /webhook/cryptobot/<sha256(token)>` | HMAC-SHA256 сырого тела + `getInvoices` |
| `WataProvider` | `WATA_TOKEN` (JWT терминала) | `POST /webhook/wata` | RSA-SHA512 `X-Signature` сырого тела + поиск транзакции по `orderId` |

Дополнительно:
* все платежи пишутся в SQLite (`PAYMENTS_DB`), уникальность
  `UNIQUE(provider, external_id)` — повторный вебхук не выдаёт вторую лицензию;
* если публичного вебхука нет, бот раз в цикл сам опрашивает статус счёта у
  провайдера, а кнопка «Проверить оплату» работает сразу;
* сумма счёта всегда сравнивается с тарифом (с учётом промокода), а финальный
  статус берётся из API, а не из тела вебхука;
* бонусные дни промокода и рефералов добавляются только воркером через
  `extra_days` в `/api/bot/issue` / `/api/admin/issue` — у бота нет секрета
  подписи лицензий;
* после оплаты админам уходит уведомление без токена лицензии;
* все внешние ошибки и исключения проходят через `logging_safety.py`: токены,
  пароли, `SVS1…` и `?token=` в логах заменяются на `<redacted>`.

### Настройка YooKassa (СБП)

1. Создать магазин, получить Shop ID и Secret Key.
2. Задать `YOOKASSA_SHOP_ID`, `YOOKASSA_SECRET_KEY`.
3. В кабинете указать URL вебхука: `https://<домен>/webhook/yookassa`
   (HTTPS, порт 443 или 8443).
4. `YOOKASSA_RETURN_URL` — страница возврата (по умолчанию ссылка на бота).
5. При прямом IP-хостинге включить `YOOKASSA_IP_CHECK=true`.

### Настройка Crypto Pay

1. В `@CryptoBot` создать приложение, скопировать токен в `CRYPTOBOT_TOKEN`.
2. URL вебхука: `https://<домен>/webhook/cryptobot/<SHA256(токена)>`.
   Вычислить: `python -c "import hashlib;print(hashlib.sha256(b'ВАШ_ТОКЕН').hexdigest())"`.
3. `CRYPTO_ASSET=USDT` (или `TON`), при необходимости `USDT_RUB_RATE` /
   `TON_RUB_RATE` как резервный курс, если API курса недоступен.
4. Бот проверяет заголовок `crypto-pay-api-signature`.

### Настройка WATA (карты и СБП)

1. Получите доступ к эквайрингу WATA: аккаунт открывается по приглашению
   менеджера, в терминале личного кабинета создайте access token (JWT, 1–5
   штук, срок 1–12 месяцев; после создания он не восстанавливается).
2. Задайте `WATA_TOKEN`; при необходимости `WATA_API_URL` (по умолчанию
   `https://api.wata.pro/api/h2h`), `WATA_CURRENCY=RUB`,
   `WATA_SUCCESS_URL` / `WATA_FAIL_URL` (по умолчанию ссылка на бота),
   `WATA_TERMINAL_ID` (если вебхуки приходят с нескольких терминалов).
3. В настройках терминала укажите webhook:
   `https://<ваш-домен>/webhook/wata` и включите тип уведомлений о транзакциях.
4. Публичный ключ для проверки подписи бот берёт сам через
   `GET https://api.wata.pro/api/h2h/public-key`. Если хотите зафиксировать
   ключ, положите PEM в `WATA_PUBLIC_KEY` (в PEM-строке сохраняются переводы
   строк).
5. Бот создаёт ссылку `POST /api/h2h/links` с уникальным `orderId`, а статус
   проверяет по `GET /api/h2h/v2/transactions?OrderId=...`. WATA ограничивает
   этот запрос до 1 в 30 секунд, поэтому бот кэширует ответ. Подписанный
   вебхук принимается и без вебхук-сервера: статус всё равно переспрашивается,
   а при лимите API используется подпись и сумма из вебхука.

### Настройка Telegram Stars

Ничего не нужно: счёт уходит `sendInvoice` с `currency="XTR"`. Оплата
подтверждается апдейтом `successful_payment`.

## Админ-панель

`/admin` или кнопки в сообщении. `ADMIN_TELEGRAM_ID` задаёт ID вручную; если
переменная пуста, первым вызвавшим `/admin` становится администратор, и ID
сохраняется в `DATA_DIR/payments.sqlite3`. `/admin whoami` показывает свой ID.

Команды: `/admin stats`, `/admin payments`, `/admin broadcast <текст>`,
`/admin ping`, `/admin issue <тариф> <android|ios> [telegram_id]`, `/admin whoami`,
`/admin backup`, `/admin promo add CODE PERCENT [DAYS] [USES]`,
`/admin promo list`, `/admin promo off CODE`. Кнопка «🔑 Выдать» открывает
мастер (тариф → устройство → Telegram ID). `/admin backup` присылает `tar.gz`
с SQLite-базой, `processed.json`, `licenses.json` и `pending.json` тем же
`sendDocument`, что и APK.
Права есть только у администратора.

## Запуск локально

```bash
export BOT_TOKEN=...            # @BotFather
export ADMIN_TELEGRAM_ID=...    # необязательно
export PUBLIC_BASE_URL=https://vpn-auth.de1.netrun.io
python -m billing_bot.handler
```

Зависимостей нет: только стандартная библиотека Python 3.10+.

## Хостинг

Бот работает **внутри воркера** Netrun (`netrun_worker/telegram_bot.py`),
отдельный сервис на Free-плане невозможен: `GET /healthz` будит воркер, бот
принимает апдейты через webhook `POST /telegram/webhook`. Подробности —
[`DEPLOY_NETRUN.md`](../DEPLOY_NETRUN.md). Для локальной отладки пригоден
long polling (`python -m billing_bot.handler`).

Bothost (резервный вариант):

1. `python scripts/build_bot_zip.py` — архив `shieldvpn-bothost-bot.zip`.
2. Профиль → «Загрузка бота из архива» → главный файл `main.py`.
3. Переменные: `BOT_TOKEN`, `DATA_DIR=/app/data`, при необходимости `YOOKASSA_*`,
   `CRYPTOBOT_TOKEN`, `WATA_TOKEN`, `WEBHOOK_ENABLED`.

Состояние (`payments.json`, `licenses.json`, `pending.json`, `payments.sqlite3`)
лежит в `DATA_DIR`. Оплаченный счёт не теряется, если воркер спит: платёж ждёт
в очереди и выдаётся сразу после ответа воркера.

## Тесты

```bash
python -m pytest tests -q
```
