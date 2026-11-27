# Франкенштейн.open-source: что взято от десяти ботов

Документ фиксирует результат анализа открытых VPN-ботов, найденных в корне
проекта, и объясняет, почему итоговый пакет остался одним — `billing_bot/` +
воркер `netrun_worker/`. Все папки-источники после переноса удалены. Никакие
токены, пароли, адреса панелей и платёжные ключи оттуда не переносились.

## Источники (были в корне)

| Папка | Стек | Что standout |
| --- | --- | --- |
| `TG VPN BOT @skladmaterialov` | aiogram 3 + 3X-UI + YooKassa | короткий welcome с тремя benefits, цена в кнопке, lifecycle «триал → ключ → напоминание», broadcast с итогом |
| `VPN BOT @skladmaterialov` | pyTelegramBotAPI + MySQL + MikroTik | FAQ-каталог, платформенный пикер, «я оплатил», step-by-step туториалы, copy-to-clipboard подсказки |
| `botVPN-master` | Go + PostgreSQL + WireGuard | цена за день в карточке тарифа, нумерованный онбординг, статусная карточка с «Продлить/Оплатить» |
| `XRay-bot-master` | aiogram 3 + SQLite + 3X-UI | компактная статусная карточка 2×2, явный discount, идемпотентные напоминания, chunking админ-выводов |
| `VpnBot-main` | только docs/config | декларативные товары; исходного кода бота нет |
| `remna-shop-main` | aiogram + Flask + SQLite | валидация промокода на вводе и применение на оплате, trial rollback, benefits-first referral, компактные key cards |
| `remnawave-bedolaga-telegram-bot-main` | aiogram + SQLAlchemy + Redis | минимальное меню команд, feature-gated кнопки, единый рендер /start и «Назад», статусные бейджи, redaction логов |
| `vless-shopbot-main` | aiogram + Flask + XUI | реферальный deep-link, webhooks, админ-панель, отзыв ключей |
| `vless-shopbot-rixxx-edition-main` | форк предыдущего + Lava/RIXXX | scoped admin commands, VIP-проценты рефералов |
| `h1cloudvless-vpn-sell-main` | aiogram + aiohttp | atomic debit/trial claim, refund on provisioning failure, idempotent payment credit, polling вместо публичного webhook, спокойный «ты»-копирайт |

## Что перенесено в `billing_bot/`

1. **Единый рендер главного экрана** (`_menu_text(user_id)`): `/start`, «В меню»
   и старые callback-кнопки показывают один и тот же текст со статусом подписки.
   Прообраз: `remnawave-bedolaga…/app/handlers/menu.py`, `start.py`.
2. **FAQ-каталог на 8 вопросов** (`core.FAQ_ITEMS`, `faq_keyboard`, `faq_text`,
   `/faq`, callback `faq:<key>`): старт, Android, iPhone, оплата, скорость,
   устройства, продление, поддержка. Прообраз: FAQ из `VPN BOT @skladmaterialov`.
3. **Метка выгодных тарифов** в кнопке (`· выгодно` для 90/365 дней) и цена за
   день — из `botVPN-master` и `XRay-bot-master`; цены по-прежнему приходят из
   `/api/plans`, второго источника цен нет.
4. **Динамическая кнопка в карточке лицензии**: «Продлить подписку» для активной
   лицензии и «Купить подписку» для истёкшей. Прообраз: статусная карточка
   `XRay-bot-master/src/handlers.py`.
5. **Подсказки «нажмите на строку, чтобы скопировать»** рядом с `<code>`-ссылками
   активации и подписки. Прообраз: copy-hints из `VPN BOT @skladmaterialov`.
6. **Доверительная копия перед оплатой**: «Данные карты видит только платёжный
   провайдер… Напомним за 3 дня…». Прообраз: trust-блок из `VPN BOT @skladmaterialov`.
7. **Нумерованный онбординг, когда подписки нет** (`no_subscription_text`).
   Прообраз: `botVPN-master/internal/handlers/bot_handlers.go`.
8. **Две вехи напоминаний**: за 7 и за 3 дня, с отдельными маркерами
   идемпотентности (ранее только за 3 дня). Прообраз:
   `remna-shop-main/…/scheduler.py`.
9. **Кнопка «Вопросы и ответы»** в главном меню рядом с «Поддержка».

Уже было в рабочем боте и **не переписывалось**: триал один раз на аккаунт,
промокоды, реферальный бонус +3 дня, история платежей, кабинет, админка,
четыре платёжных провайдера с подписанными webhook-ами, пакетная отправка APK и
семи визуалов, redaction токенов в логах, идемпотентность платежей.

## Что сознательно НЕ переносилось

- aiogram / SQLAlchemy / Redis / Postgres / MySQL / FastAPI / QR / 3X-UI /
  Marzban / MikroTik / WireGuard-over-SSH и любой pip-стек: воркер работает на
  stdlib + Flask.
- Хардкод секретов, токенов, паролей БД, админов панелей, IP-адресов; defaults
  `admin/admin`; отладочная печать signing input; *.pyc с секретами; старые логи.
- Unsigned webhooks, `VERIFY_SSL=False`, `os.system(sudo restart)`, f-string SQL,
  `random.choice` для паролей, ручной «Я оплатил» без проверки суммы.
- Выводы реферальных денег на карты/банк и KYC-сценарии: для нашего продукта
  достаточно промокодов и бонусных дней.
- `goods.json` как второй источник цен: цены остаются в `plans.py`.
- QR-коды: без внешних зависимостей; ссылки копируются текстом.

Итог: один рабочий пакет `billing_bot/` (stdlib) внутри `netrun_worker/`, без
дубликатов и без секретов из открытых репозиториев.
