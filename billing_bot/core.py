# -*- coding: utf-8 -*-
"""Чистая логика бота: клавиатуры, callback-и и тексты.

Здесь нет сети и Telegram API — всё это можно покрыть обычными unit-тестами.
Тарифы приходят снаружи (из воркера через `/api/plans`), чтобы цены в боте, на
сайте и в приложении нельзя было рассинхронизировать.

Тексты брендовые и нейтральные: клиенту не нужно знать, как устроена сеть
серверов. Есть только сеть ShieldVPN, автовыбор узла и предсказуемая работа.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping
from urllib.parse import quote

DEVICE_ANDROID = "android"
DEVICE_IOS = "ios"
DEVICES = (DEVICE_ANDROID, DEVICE_IOS)

PAY_STARS = "stars"
PAY_SBP = "sbp"
PAY_CRYPTO = "crypto"
PAY_WATA = "wata"
PAY_METHODS = (PAY_STARS, PAY_SBP, PAY_CRYPTO, PAY_WATA)

PAYMENT_TITLES = {
    PAY_STARS: "Звёзды Telegram",
    PAY_SBP: "СБП",
    PAY_CRYPTO: "Криптовалюта",
    PAY_WATA: "Карта через WATA",
}

Plan = Mapping[str, Any]


def device_title(device: str) -> str:
    return "Android" if device == DEVICE_ANDROID else "iPhone / iPad"


def activation_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/activate/{quote(token, safe='')}"


def subscription_url(base_url: str, token: str, device: str, client: str = "") -> str:
    """Ссылка подписки под конкретный клиент.

    INCY на iOS понимает только TCP + Reality, поэтому там отдельный файл.
    Наш APK и Happ получают основной поток с XHTTP.
    """
    if device == DEVICE_IOS and client == "incy":
        path = "incy.txt"
    else:
        path = "auto_happ.txt"
    return f"{base_url.rstrip('/')}/sub/{path}?token={quote(token, safe='')}"


def format_price(price_rub: int) -> str:
    return f"{int(price_rub)} ₽"


def plan_button_text(plan: Plan) -> str:
    return (
        f"{plan['title']} — {format_price(int(plan['price_rub']))} "
        f"({int(plan.get('price_stars') or 0)} ⭐)"
    )


def plan_by_id(plans: Iterable[Plan], plan_id: str) -> Plan | None:
    for plan in plans:
        if str(plan.get("id")) == plan_id:
            return plan
    return None


def start_text(plans: Iterable[Plan], trial_days: int) -> str:
    prices = "\n".join(
        f"• {plan['title']} — <b>{format_price(int(plan['price_rub']))}</b>"
        for plan in plans
    )
    return (
        "🛡 <b>ShieldVPN</b> — собственная сеть серверов в Европе и США.\n\n"
        "⚡ Автовыбор узла по пингу, YouTube без замедления, "
        "подключение в одно касание.\n\n"
        f"🎁 Пробный период: <b>{trial_days} дня</b>, один раз на аккаунт.\n\n"
        f"Тарифы:\n{prices}\n\n"
        "Выберите, что нужно:"
    )


def main_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "🎁 Пробный период", "callback_data": "trial:pick"},
                {"text": "💳 Купить подписку", "callback_data": "buy:pick"},
            ],
            [
                {"text": "🔑 Моя подписка", "callback_data": "mine"},
                {"text": "📱 Как подключиться", "callback_data": "help:pick"},
            ],
        ]
    }


def device_keyboard(action: str) -> dict[str, Any]:
    rows = [
        [
            {"text": "🤖 Android", "callback_data": f"{action}:{DEVICE_ANDROID}"},
            {"text": "🍏 iPhone / iPad", "callback_data": f"{action}:{DEVICE_IOS}"},
        ]
    ]
    if action == "help":
        rows.append([{"text": "🌐 Incy на Android", "callback_data": "help:incy"}])
    rows.append([{"text": "← Назад", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def plans_keyboard(device: str, plans: Iterable[Plan]) -> dict[str, Any]:
    rows = [
        [{"text": plan_button_text(plan), "callback_data": f"plan:{plan['id']}:{device}"}]
        for plan in plans
    ]
    rows.append([{"text": "← Назад", "callback_data": "buy:pick"}])
    return {"inline_keyboard": rows}


def payment_method_keyboard(plan_id: str, device: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {
                    "text": "💳 Оплатить СБП",
                    "callback_data": f"pay:{PAY_SBP}:{plan_id}:{device}",
                }
            ],
            [
                {
                    "text": "₿ Оплатить криптой",
                    "callback_data": f"pay:{PAY_CRYPTO}:{plan_id}:{device}",
                }
            ],
            [
                {
                    "text": "💳 Оплатить картой (WATA)",
                    "callback_data": f"pay:{PAY_WATA}:{plan_id}:{device}",
                }
            ],
            [
                {
                    "text": "⭐ Оплатить звёздами",
                    "callback_data": f"pay:{PAY_STARS}:{plan_id}:{device}",
                }
            ],
            [{"text": "← Другой тариф", "callback_data": "buy:pick"}],
        ]
    }


def payment_link_keyboard(url: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "💳 Перейти к оплате", "url": url}],
            [
                {"text": "🔄 Проверить оплату", "callback_data": "check:link"},
                {"text": "← В меню", "callback_data": "menu"},
            ],
        ]
    }


def check_keyboard(row_id: int) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "🔄 Проверить оплату", "callback_data": f"check:{int(row_id)}"}],
            [{"text": "← В меню", "callback_data": "menu"}],
        ]
    }


def trial_used_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "💳 Купить подписку", "callback_data": "buy:pick"}],
            [{"text": "← В меню", "callback_data": "menu"}],
        ]
    }


def parse_callback(data: str) -> tuple[str, str] | None:
    """'trial:android' → ('trial', 'android'); неизвестное — None."""
    parts = (data or "").split(":")
    if len(parts) != 2:
        return None
    action, value = parts
    if action in ("trial", "buy", "help"):
        return action, value
    return None


def parse_plan_callback(data: str) -> tuple[str, str] | None:
    """'plan:m3:ios' → ('m3', 'ios')."""
    parts = (data or "").split(":")
    if len(parts) != 3 or parts[0] != "plan":
        return None
    _, plan_id, device = parts
    if device not in DEVICES or not plan_id:
        return None
    return plan_id, device


def parse_pay_callback(data: str) -> tuple[str, str, str] | None:
    """'pay:crypto:m3:ios' → ('crypto', 'm3', 'ios')."""
    parts = (data or "").split(":")
    if len(parts) != 4 or parts[0] != "pay":
        return None
    _, method, plan_id, device = parts
    if method not in PAY_METHODS or device not in DEVICES or not plan_id:
        return None
    return method, plan_id, device


def payment_payload(plan_id: str, device: str, user_id: int) -> str:
    return f"v1|{plan_id}|{device}|{int(user_id)}"


def parse_payment_payload(payload: str) -> tuple[str, str, int] | None:
    parts = (payload or "").split("|")
    if len(parts) != 4 or parts[0] != "v1":
        return None
    _, plan_id, device, raw_user = parts
    if not plan_id or device not in DEVICES:
        return None
    try:
        user_id = int(raw_user)
    except ValueError:
        return None
    return plan_id, device, user_id


def incy_caveat() -> str:
    return (
        "⚠️ Incy — совместимый клиент, но подключение через него может быть "
        "нестабильным: нет автовыбора узла по пингу и готовой настройки под "
        "YouTube. Наше приложение работает предсказуемее."
    )


def license_text(
    device: str,
    token: str,
    base_url: str,
    expires_on: str,
    days_left: int,
    apk_url: str,
    happ_url: str,
    incy_url: str,
) -> str:
    activate = activation_url(base_url, token)
    if device == DEVICE_ANDROID:
        sub = subscription_url(base_url, token, DEVICE_ANDROID, "happ")
        app_link = (
            "1. Установите приложение ShieldVPN (рекомендуемый способ):\n"
            f"{apk_url}\n\n"
            "2. Откройте его и на экране активации вставьте эту ссылку:\n"
            f"<code>{activate}</code>\n\n"
            "Приложение само подтянет серверы и настроит маршрутизацию YouTube."
        )
        extra = (
            "\n\nЕсли хотите подключиться через Incy, используйте подписку:\n"
            f"<code>{subscription_url(base_url, token, DEVICE_ANDROID, 'incy')}</code>\n"
            f"Клиент: {incy_url}\n"
            f"{incy_caveat()}"
        )
    else:
        incy_sub = subscription_url(base_url, token, DEVICE_IOS, "incy")
        happ_sub = subscription_url(base_url, token, DEVICE_IOS, "happ")
        app_link = (
            "🍏 <b>iPhone / iPad</b> — подписка для INCY:\n\n"
            f"<code>{incy_sub}</code>\n\n"
            f"Скачать INCY: {incy_url}\n\n"
            "Happ (альтернатива):\n"
            f"<code>{happ_sub}</code>\n"
            f"Скачать Happ: {happ_url}"
        )
        extra = (
            "\n\nСтраница активации (если нужно скопировать ссылку ещё раз):\n"
            f"{activate}"
        )

    return (
        f"✅ Подписка активна до <b>{expires_on}</b> (осталось {days_left} дн.).\n\n"
        f"{app_link}{extra}\n\n"
        "Сохраните это сообщение: по нему можно восстановить доступ."
    )


def platform_text(
    client: str,
    token: str,
    base_url: str,
    apk_url: str,
    incy_url: str,
) -> str:
    activate = activation_url(base_url, token)
    if client == "apk":
        return (
            "🤖 <b>ShieldVPN для Android</b>\n\n"
            f"Скачайте: {apk_url}\n\n"
            "Откройте приложение и вставьте ссылку активации:\n"
            f"<code>{activate}</code>\n\n"
            "Серверы и маршрутизация YouTube настроятся автоматически."
        )
    return (
        "🌐 <b>INCY</b>\n\n"
        f"Скачайте: {incy_url}\n\n"
        "Добавьте подписку:\n"
        f"<code>{subscription_url(base_url, token, DEVICE_ANDROID, 'incy')}</code>\n\n"
        f"{incy_caveat()}"
    )


def license_keyboard(device: str) -> dict[str, Any]:
    if device == DEVICE_ANDROID:
        return {
            "inline_keyboard": [
                [
                    {"text": "🤖 Наше приложение", "callback_data": "platform:apk"},
                    {"text": "🌐 Через Incy", "callback_data": "platform:incy"},
                ],
                [{"text": "← В меню", "callback_data": "menu"}],
            ]
        }
    return {
        "inline_keyboard": [
            [{"text": "← В меню", "callback_data": "menu"}],
        ]
    }


def no_subscription_text() -> str:
    return (
        "На этом аккаунте пока нет активной подписки.\n\n"
        "Возьмите пробный период на 3 дня или оформите подписку — "
        "ссылка активации придёт сюда же."
    )


def expiry_text(days_left: int, expires_on: str) -> str:
    """Напоминание за несколько дней до конца подписки."""
    if days_left <= 1:
        head = "⏰ <b>Подписка заканчивается сегодня</b>"
    else:
        head = f"⏰ <b>Подписка заканчивается через {days_left} дн.</b>"
    tail = f" (до {expires_on})" if expires_on else ""
    return (
        f"{head}{tail}.\n\n"
        "Продлите заранее, чтобы VPN не отключился и YouTube продолжал "
        "работать без замедления."
    )


def expired_text(expires_on: str) -> str:
    tail = f" (истекла {expires_on})" if expires_on else ""
    return (
        f"⌛ <b>Подписка закончилась</b>{tail}.\n\n"
        "Продлите её, чтобы снова подключиться к серверам ShieldVPN."
    )


def renewal_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "💳 Продлить подписку", "callback_data": "buy:pick"}],
        ]
    }


def admin_help_text(plans: Iterable[Plan]) -> str:
    ids = ", ".join(str(plan.get("id")) for plan in plans)
    return (
        "<b>Панель управления</b>\n\n"
        "Кнопки ниже или команды:\n"
        "<code>/admin stats</code> — сводка по аккаунтам и платежам\n"
        "<code>/admin payments</code> — последние платежи\n"
        "<code>/admin broadcast &lt;текст&gt;</code> — рассылка\n"
        "<code>/admin whoami</code> — ваш Telegram ID\n"
        "<code>/admin ping</code> — проверка воркера\n"
        "<code>/admin issue &lt;тариф&gt; &lt;android|ios&gt; [telegram_id]</code>\n"
        f"Тарифы: {ids}"
    )


def admin_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📊 Сводка", "callback_data": "admin:stats"},
                {"text": "🧾 Платежи", "callback_data": "admin:payments"},
            ],
            [
                {"text": "📢 Рассылка", "callback_data": "admin:broadcast"},
                {"text": "🔑 Выдать", "callback_data": "admin:issue"},
            ],
            [
                {"text": "🩺 Проверка", "callback_data": "admin:ping"},
                {"text": "ℹ️ Команды", "callback_data": "admin:help"},
            ],
        ]
    }


def help_text(device: str, apk_url: str, happ_url: str, incy_url: str) -> str:
    if device == DEVICE_ANDROID:
        return (
            "🤖 <b>Android — рекомендуемый способ</b>\n\n"
            "1. Скачайте ShieldVPN:\n"
            f"{apk_url}\n"
            "2. Разрешите установку из неизвестных источников.\n"
            "3. Откройте приложение и вставьте ссылку активации из бота.\n"
            "4. Нажмите «Подключиться» и разрешите VPN.\n\n"
            f"{incy_caveat()}\n"
            f"Incy: {incy_url}"
        )
    return (
        "🍏 <b>iPhone / iPad</b>\n\n"
        "1. Установите INCY:\n"
        f"{incy_url}\n"
        "2. Скопируйте ссылку подписки из бота (она уже для INCY).\n"
        "3. В приложении выберите «Добавить подписку» и вставьте ссылку.\n"
        "4. Подключитесь к ближайшему серверу.\n\n"
        f"Happ (альтернатива): {happ_url}"
    )
