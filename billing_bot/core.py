# -*- coding: utf-8 -*-
"""Чистая логика бота: клавиатуры, callback-и и тексты.

Здесь нет сети и Telegram API — всё это можно покрыть обычными unit-тестами.
Тарифы приходят снаружи (из воркера через `/api/plans`), чтобы цены в боте, на
сайте и в приложении нельзя было рассинхронизировать.

Тексты брендовые и нейтральные: клиенту не нужны детали инфраструктуры —
быстрые узлы, автоподбор и предсказуемая работа.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any, Iterable, Mapping
from urllib.parse import quote

try:  # запуск как пакет: python -m billing_bot.core
    from .legal_texts import DOCUMENT_TITLES
except ImportError:  # запуск как скрипт
    from legal_texts import DOCUMENT_TITLES  # type: ignore[no-redef]

#: Провайдер ограничивает одну транзакцию 10 000 ₽.
MAX_PAYMENT_RUB = 10_000

DEVICE_ANDROID = "android"
DEVICE_IOS = "ios"
DEVICES = (DEVICE_ANDROID, DEVICE_IOS)

PAY_STARS = "stars"
PAY_SBP = "sbp"
PAY_CRYPTO = "crypto"
PAY_PLATEGA_CARD = "platega_card"
PAY_PLATEGA_SBP = "platega_sbp"
#: Platega — основной шлюз: карты и СБП, затем Stars и резервная крипта.
PAY_METHODS = (PAY_PLATEGA_CARD, PAY_PLATEGA_SBP, PAY_STARS, PAY_CRYPTO, PAY_SBP)

PAYMENT_TITLES = {
    PAY_STARS: "Звёзды Telegram",
    PAY_SBP: "СБП (резерв)",
    PAY_CRYPTO: "Криптовалюта",
    PAY_PLATEGA_CARD: "Карта — Platega",
    PAY_PLATEGA_SBP: "СБП — Platega",
}

#: Резервный канал для INCY: запасная ссылка на случай недоступности основного адреса.
INCY_BACKUP_URL = (
    "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/"
    "main/generated/incy_backup.txt"
)

#: PLMN оператора: MCC 250 + MNC. Нормализуем "25001", "250 01", "250-01".
PLMN_RE = re.compile(r"^250[\s-]?(\d{2})$")
OPERATOR_LABELS = {
    "250-01": "МТС",
    "250-02": "МегаФон",
    "250-99": "Билайн",
    "250-20": "t2 / Tele2",
    "250-19": "Альфа-Связь",
    "250-50": "SberMobile",
    "250-45": "Газпромбанк Мобайл",
    "250-35": "МОТИВ",
}

#: Промокод: только буквы/цифры и подчёркивание, 3–24 символа.
PROMO_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
PROMO_MAX_PERCENT = 90
PROMO_MAX_DAYS = 365
#: Бонус пригласившему за первого оплаченного друга (добавляется к следующей лицензии).
REFERRAL_BONUS_DAYS = 3

Plan = Mapping[str, Any]


def device_title(device: str) -> str:
    return "Android" if device == DEVICE_ANDROID else "iPhone / iPad"


def activation_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/activate/{quote(token, safe='')}"


def normalize_plmn(value: str) -> str:
    """Вернуть PLMN в виде `250-XX`, если это российский оператор."""
    match = PLMN_RE.fullmatch(str(value or "").strip())
    return f"250-{match.group(1)}" if match else ""


def operator_title(plmn: str) -> str:
    return OPERATOR_LABELS.get(normalize_plmn(plmn), "Другой оператор")


def subscription_url(
    base_url: str,
    token: str,
    device: str,
    client: str = "",
    operator_plmn: str = "",
) -> str:
    """Ссылка подписки под конкретный клиент.

    TASKO APK (Android) получает /sub/auto_happ.txt (legacy filename, XHTTP+Reality).
    INCY (Android/iOS) получает /sub/incy.txt (TCP+Reality+Vision, Auto + countries).
    """
    if client == "incy" or device == DEVICE_IOS:
        path = "incy.txt"
    else:
        path = "auto_happ.txt"
    url = f"{base_url.rstrip('/')}/sub/{path}?token={quote(token, safe='')}"
    plmn = normalize_plmn(operator_plmn)
    return f"{url}&operator={plmn}" if plmn else url


def format_price(price_rub: int) -> str:
    return f"{int(price_rub)} ₽"


def parse_start_referral(text: str) -> int:
    """Возвращает ID пригласившего из deep link `/start ref_12345`."""
    match = re.match(r"^/start(?:@[\w_]+)?[\s_]+(?:ref_?)?(\d+)$", str(text).strip(), re.I)
    if not match:
        return 0
    try:
        return int(match.group(1))
    except ValueError:
        return 0


def referral_link(bot_username: str, user_id: int) -> str:
    username = str(bot_username or "").strip().lstrip("@")
    if not username or user_id <= 0:
        return ""
    return f"https://t.me/{username}?start=ref{int(user_id)}"


def apply_promo_to_plan(plan: Plan, promo: Mapping[str, Any]) -> dict[str, Any]:
    """Копия тарифа со скидкой; исходные тарифы воркера не изменяются."""
    percent = max(0, min(PROMO_MAX_PERCENT, int(promo.get("percent") or 0)))
    result = dict(plan)
    rub = int(plan.get("price_rub") or 0)
    stars = int(plan.get("price_stars") or 0)
    result["price_rub"] = max(1, round(rub * (100 - percent) / 100))
    result["price_stars"] = max(1, round(stars * (100 - percent) / 100))
    result["title"] = f"{plan.get('title', '')} (−{percent}%)".strip()
    result["promo"] = str(promo.get("code") or "")
    result["bonus_days"] = max(0, min(PROMO_MAX_DAYS, int(promo.get("bonus_days") or 0)))
    return result


def plan_button_text(plan: Plan) -> str:
    price = int(plan["price_rub"])
    days = int(plan.get("days") or 0)
    per_day = f" · {format_price(max(1, round(price / days)))}/день" if days > 0 else ""
    badge = " · выгодно" if days >= 90 else ""
    return (
        f"{plan['title']} — {format_price(price)} "
        f"({int(plan.get('price_stars') or 0)} ⭐){per_day}{badge}"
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
        "<b>TASKO VPN</b> — быстрые узлы с автоподбором по пингу.\n\n"
        "Автовыбор узла по минимальному пингу, стабильное зашифрованное "
        "соединение в одно касание.\n\n"
        f"Пробный период: <b>{trial_days} дня</b>, один раз на аккаунт.\n\n"
        f"Тарифы:\n{prices}\n\n"
        "Выберите, что нужно:"
    )


def channel_url(channel_id: str) -> str:
    """Ссылка на канал из `@username` или готового URL; числовой ID не даёт ссылки."""
    value = str(channel_id or "").strip()
    if not value:
        return ""
    if value.startswith("https://t.me/") or value.startswith("http://t.me/"):
        return value
    if value.startswith("@"):
        return f"https://t.me/{value[1:]}"
    return ""


def subscribe_text(channel_title: str = "TASKO VPN") -> str:
    title = html.escape(str(channel_title or "TASKO VPN"))
    return (
        f"<b>Подпишитесь на канал {title}</b>\n\n"
        "Там выходят обновления, инструкции и акции. "
        "Подписка обязательна для использования бота.\n\n"
        "1. Откройте канал по кнопке ниже и нажмите «Подписаться».\n"
        "2. Вернитесь сюда и нажмите «Проверить подписку»."
    )


def subscribe_keyboard(channel_id: str) -> dict[str, Any]:
    """Кнопка канала + проверка подписки после возврата в бот."""
    rows: list[list[dict[str, Any]]] = []
    url = channel_url(channel_id)
    if url:
        rows.append([{"text": "Подписаться на канал", "url": url}])
    rows.append([{"text": "Проверить подписку", "callback_data": "sub:check"}])
    return {"inline_keyboard": rows}


def legal_keyboard() -> dict[str, Any]:
    """Отдельные кнопки с документами — доступны без подписки."""
    rows = [
        [
            {
                "text": DOCUMENT_TITLES["privacy"],
                "callback_data": "legal:privacy",
            }
        ],
        [
            {
                "text": DOCUMENT_TITLES["terms"],
                "callback_data": "legal:terms",
            }
        ],
        [
            {
                "text": DOCUMENT_TITLES["support"],
                "callback_data": "legal:support",
            }
        ],
        [
            {
                "text": DOCUMENT_TITLES["tariffs"],
                "callback_data": "legal:tariffs",
            }
        ],
        [{"text": "Назад", "callback_data": "menu"}],
    ]
    return {"inline_keyboard": rows}


WEBAPP_URL = "https://taskovpn-sub.pages.dev/webapp/"


def main_keyboard(support_url: str = "") -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = [
        [{"text": "Открыть мини-приложение", "web_app": {"url": WEBAPP_URL}}],
        [
            {"text": "Пробный период", "callback_data": "trial:pick"},
            {"text": "Купить подписку", "callback_data": "buy:pick"},
        ],
        [
            {"text": "Моя подписка", "callback_data": "mine"},
            {"text": "Как подключиться", "callback_data": "help:pick"},
        ],
        [
            {"text": "Кабинет", "callback_data": "cabinet"},
            {"text": "Промокод", "callback_data": "promo:input"},
        ],
        [
            {"text": "Скачать клиенты", "callback_data": "downloads"},
            {"text": "Документы", "callback_data": "legal:list"},
        ],
    ]
    faq_button = {"text": "Вопросы и ответы", "callback_data": "faq:list"}
    if support_url:
        rows.append([faq_button, {"text": "Поддержка", "url": support_url}])
    else:
        rows.append([faq_button])
    return {"inline_keyboard": rows}


def device_keyboard(action: str) -> dict[str, Any]:
    rows = [
        [
            {"text": "Android", "callback_data": f"{action}:{DEVICE_ANDROID}"},
            {"text": "iPhone / iPad", "callback_data": f"{action}:{DEVICE_IOS}"},
        ]
    ]
    if action == "help":
        rows.append([{"text": "Incy на Android", "callback_data": "help:incy"}])
    rows.append([{"text": "Назад", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def plans_keyboard(
    device: str, plans: Iterable[Plan], support_url: str = ""
) -> dict[str, Any]:
    rows = [
        [{"text": plan_button_text(plan), "callback_data": f"plan:{plan['id']}:{device}"}]
        for plan in plans
    ]
    back = [{"text": "Назад", "callback_data": "buy:pick"}]
    if support_url:
        back.append({"text": "Поддержка", "url": support_url})
    rows.append(back)
    return {"inline_keyboard": rows}


def payment_method_keyboard(plan_id: str, device: str) -> dict[str, Any]:
    """PlategaFirst: карта и СБП — основные способы, остальные — запасные."""
    rows = [
        [
            {
                "text": "Карта — Platega",
                "callback_data": f"pay:{PAY_PLATEGA_CARD}:{plan_id}:{device}",
            }
        ],
        [
            {
                "text": "СБП — Platega",
                "callback_data": f"pay:{PAY_PLATEGA_SBP}:{plan_id}:{device}",
            }
        ],
        [
            {
                "text": "Звёзды Telegram ⭐",
                "callback_data": f"pay:{PAY_STARS}:{plan_id}:{device}",
            }
        ],
        [
            {
                "text": "Криптовалюта (USDT / TON)",
                "callback_data": f"pay:{PAY_CRYPTO}:{plan_id}:{device}",
            }
        ],
        [{"text": "Другой тариф", "callback_data": "buy:pick"}],
    ]
    return {"inline_keyboard": rows}


def payment_link_keyboard(url: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "Перейти к оплате", "url": url}],
            [
                {"text": "🔄 Проверить оплату", "callback_data": "check:link"},
                {"text": "В меню", "callback_data": "menu"},
            ],
        ]
    }


def check_keyboard(row_id: int) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "🔄 Проверить оплату", "callback_data": f"check:{int(row_id)}"}],
            [{"text": "В меню", "callback_data": "menu"}],
        ]
    }


def trial_used_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "Купить подписку", "callback_data": "buy:pick"}],
            [{"text": "В меню", "callback_data": "menu"}],
        ]
    }


def parse_callback(data: str) -> tuple[str, str] | None:
    """'trial:android' → ('trial', 'android'); неизвестное — None."""
    parts = (data or "").split(":")
    if len(parts) != 2:
        return None
    action, value = parts
    if action in ("trial", "buy", "help", "legal"):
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
    if method == "platega":
        method = PAY_PLATEGA_CARD
    if method not in PAY_METHODS or device not in DEVICES or not plan_id:
        return None
    return method, plan_id, device


def payment_payload(
    plan_id: str, device: str, user_id: int, promo: str = "", invoice_id: str = ""
) -> str:
    """`v1|тариф|устройство|ID|[промо]|[invoice]` — invoice привязывает Stars к строке БД."""
    base = f"v1|{plan_id}|{device}|{int(user_id)}"
    code = re.sub(r"[^A-Za-z0-9_]", "", str(promo or ""))[:24]
    invoice = re.sub(r"[^A-Za-z0-9_-]", "", str(invoice_id or ""))[:64]
    if invoice:
        return f"{base}|{code}|{invoice}"
    return f"{base}|{code}" if code else base


def parse_payment_payload_with_invoice(
    payload: str,
) -> tuple[str, str, int, str, str] | None:
    """Разбирает 4/5/6 полей; 6-е поле — ID invoice для Stars."""
    parts = (payload or "").split("|")
    if len(parts) not in (4, 5, 6) or parts[0] != "v1":
        return None
    _, plan_id, device, raw_user = parts[:4]
    if not plan_id or device not in DEVICES:
        return None
    try:
        user_id = int(raw_user)
    except ValueError:
        return None
    promo = parts[4] if len(parts) >= 5 else ""
    invoice_id = parts[5] if len(parts) == 6 else ""
    return plan_id, device, user_id, promo, invoice_id


def parse_payment_payload_ex(payload: str) -> tuple[str, str, int, str] | None:
    """Разбирает и старый формат, и формат с промокодом/invoice."""
    parsed = parse_payment_payload_with_invoice(payload)
    if parsed is None:
        return None
    plan_id, device, user_id, promo, _invoice_id = parsed
    return plan_id, device, user_id, promo


def parse_payment_payload(payload: str) -> tuple[str, str, int] | None:
    parsed = parse_payment_payload_ex(payload)
    if parsed is None:
        return None
    plan_id, device, user_id, _promo = parsed
    return plan_id, device, user_id


def incy_caveat() -> str:
    return (
        "Incy — совместимый клиент: в подписке Auto + список стран. "
        "Первая кнопка Auto объединяет все серверы и выбирает лучший по "
        "минимальному пингу, ниже — список стран, внутри каждой страны также "
        "выбран лучший сервер. Для стабильной работы рекомендуем наше приложение."
    )


def client_keyboard() -> dict[str, Any]:
    """Клиенты Android: бот присылает APK файлом, Incy — совместимый клиент."""
    return {
        "inline_keyboard": [
            [
                {"text": "TASKO VPN (APK)", "callback_data": "platform:apk"},
                {"text": "Incy", "callback_data": "platform:incy"},
            ],
            [{"text": "В меню", "callback_data": "menu"}],
        ]
    }


def download_keyboard(links: Mapping[str, str]) -> dict[str, Any]:
    """Только рабочие бесплатные клиенты; десктоп — открытый v2rayN."""

    rows: list[list[dict[str, Any]]] = []
    pairs = (
        ("Android · TASKO VPN (APK)", "android_apk"),
        ("Android · INCY", "ios_incy"),
        ("iPhone / iPad · INCY", "ios_incy"),
    )
    for label, key in pairs:
        url = str(links.get(key, "") or "").strip()
        if not url:
            continue
        rows.append([{"text": label, "url": url}])
    rows.append([{"text": "В меню", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def downloads_text(links: Mapping[str, str], support_url: str = "") -> str:
    del links
    lines = [
        "<b>Клиенты TASKO VPN</b>",
        "",
        "Android: TASKO VPN (APK) или INCY.",
        "iPhone и iPad: только INCY.",
        "Другие платформы и клиенты не поддерживаются.",
    ]
    if support_url:
        lines.append(f"\nПоддержка: {html.escape(support_url)}")
    return "\n".join(lines)


def cabinet_keyboard(site_url: str = "") -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = [
        [
            {"text": "Моя подписка", "callback_data": "mine"},
            {"text": "История платежей", "callback_data": "history"},
        ],
        [
            {"text": "Промокод", "callback_data": "promo:input"},
            {"text": "Приглашения", "callback_data": "referral"},
        ],
    ]
    if site_url:
        rows.append([{"text": "Открыть сайт", "url": site_url}])
    rows.append([{"text": "В меню", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def promo_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "Выбрать тариф", "callback_data": "buy:pick"}],
            [{"text": "Кабинет", "callback_data": "cabinet"}],
            [{"text": "В меню", "callback_data": "menu"}],
        ]
    }


def history_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "Купить подписку", "callback_data": "buy:pick"}],
            [{"text": "Кабинет", "callback_data": "cabinet"}],
        ]
    }


def referral_keyboard(link: str) -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    if link:
        rows.append([{"text": "Поделиться ссылкой", "url": link}])
    rows.extend(
        [
            [{"text": "Промокод", "callback_data": "promo:input"}],
            [{"text": "Кабинет", "callback_data": "cabinet"}],
        ]
    )
    return {"inline_keyboard": rows}


def license_text(
    device: str,
    token: str,
    base_url: str,
    expires_on: str,
    days_left: int,
    happ_url: str,
    incy_url: str,
    plan: str = "",
    issued_on: str = "",
    operator_plmn: str = "",
    expires_unix: int = 0,
) -> str:
    activate = activation_url(base_url, token)
    plmn = normalize_plmn(operator_plmn)
    wl_note = (
        f"\n\nОператор: <b>{html.escape(operator_title(plmn))}</b> — "
        "первая строка Auto в INCY уже настроена под него."
        if plmn
        else "\n\nВыберите оператора кнопкой ниже — ссылка INCY обновится автоматически."
    )
    details = ""
    if plan or issued_on:
        parts = []
        if plan:
            parts.append(f"Тариф: <code>{html.escape(str(plan))}</code>")
        if issued_on:
            parts.append(f"Выдана: {html.escape(str(issued_on))}")
        details = "\n".join(parts) + "\n\n"
    if device == DEVICE_ANDROID:
        app_link = (
            "1. Нажмите кнопку «TASKO VPN (APK)» ниже — бот пришлёт "
            "установочный файл.\n\n"
            "2. Установите его и на экране активации вставьте ссылку:\n"
            f"<code>{activate}</code>\n"
            "Нажмите на строку выше, чтобы скопировать.\n\n"
            "Приложение само подтянет серверы и настроит защищённое соединение."
        )
        extra = (
            "\n\nЕсли хотите подключиться через Incy, используйте подписку:\n"
            f"<code>{subscription_url(base_url, token, DEVICE_ANDROID, 'incy', plmn)}</code>\n"
            "Нажмите на строку выше, чтобы скопировать.\n"
            f"Клиент: {incy_url}\n"
            f"{incy_caveat()}{wl_note}"
        )
    else:
        incy_sub = subscription_url(base_url, token, DEVICE_IOS, "incy", plmn)
        app_link = (
            "<b>iPhone / iPad</b> — только INCY "
            "(Auto + список стран, лучший сервер по пингу):\n\n"
            f"<code>{incy_sub}</code>\n"
            "Нажмите на строку выше, чтобы скопировать.\n\n"
            f"Скачать INCY: {incy_url}\n\n"
            "Другие клиенты для iOS не поддерживаются."
        )
        extra = (
            "\n\nСтраница активации (если нужно скопировать ссылку ещё раз):\n"
            f"{activate}{wl_note}"
        )

    remaining = _remaining_label(days_left, expires_on, expires_unix)
    if remaining.startswith("Активна до "):
        rem = remaining.replace("Активна до ", "активна до <b>", 1).replace(" (", "</b> (", 1)
    else:
        rem = remaining
    return (
        f"Подписка {rem}.\n"
        f"{details}\n{app_link}{extra}\n\n"
        "????????? ??? ?????????: ?? ???? ????? ???????????? ??????."
    )


def platform_text(
    client: str,
    token: str,
    base_url: str,
    incy_url: str,
    operator_plmn: str = "",
) -> str:
    activate = activation_url(base_url, token)
    plmn = normalize_plmn(operator_plmn)
    if client == "apk":
        return (
            "<b>TASKO VPN для Android</b>\n\n"
            "APK уже отправлен файлом выше — ссылки на скачивание нет, "
            "файл работает без интернета после установки.\n\n"
            "Откройте приложение и вставьте ссылку активации:\n"
            f"<code>{activate}</code>\n"
            "Нажмите на строку выше, чтобы скопировать.\n\n"
            "Серверы и защищённое соединение настроятся автоматически."
        )
    return (
        "<b>INCY</b>\n\n"
        f"Скачайте: {incy_url}\n\n"
        "Добавьте подписку:\n"
        f"<code>{subscription_url(base_url, token, DEVICE_ANDROID, 'incy', plmn)}</code>\n"
        "Нажмите на строку выше, чтобы скопировать.\n\n"
        "Резервный канал INCY (если основная ссылка не открывается):\n"
        f"<code>{html.escape(INCY_BACKUP_URL)}</code>\n"
        "Доступность зависит от оператора — это запасной адрес, не гарантия.\n\n"
        f"{incy_caveat()}"
    )


def operator_keyboard(selected: str = "") -> dict[str, Any]:
    """Бесплатный выбор оператора: ссылка INCY пересобирается с `operator=`."""
    current = normalize_plmn(selected)
    rows: list[list[dict[str, Any]]] = []
    items = list(OPERATOR_LABELS.items())
    for index in range(0, len(items), 2):
        row: list[dict[str, Any]] = []
        for plmn, title in items[index:index + 2]:
            marker = "✓ " if plmn == current else ""
            row.append(
                {"text": f"{marker}{title}", "callback_data": f"wl:{plmn}"}
            )
        rows.append(row)
    off = "✓ " if not current else ""
    rows.append([{"text": f"{off}Без оператора", "callback_data": "wl:off"}])
    return {"inline_keyboard": rows}


def license_keyboard(
    device: str, days_left: int = 0, operator_plmn: str = ""
) -> dict[str, Any]:
    keyboard = (
        client_keyboard() if device == DEVICE_ANDROID else main_keyboard()
    )
    label = "Продлить подписку" if int(days_left) > 0 else "Купить подписку"
    keyboard["inline_keyboard"].insert(
        0, [{"text": label, "callback_data": "buy:pick"}]
    )
    wl_rows = operator_keyboard(operator_plmn)["inline_keyboard"]
    keyboard["inline_keyboard"][1:1] = wl_rows
    return keyboard


def no_subscription_text() -> str:
    return (
        "На этом аккаунте пока нет активной подписки.\n\n"
        "Как начать:\n"
        "1. Возьмите пробный период на 3 дня или выберите тариф.\n"
        "2. Укажите устройство — Android или iPhone/iPad.\n"
        "3. Сохраните пришедшую ссылку: она активирует доступ.\n\n"
        "Никаких ручных настроек серверов — приложение сделает это само."
    )


def _remaining_label(days_left: int, expires_on: str = "", expires_unix: int = 0) -> str:
    import time as _time
    if expires_unix:
        remaining = int(expires_unix) - int(_time.time())
    else:
        remaining = int(days_left) * 86400
    if remaining <= 0:
        return f"Истекла{f' ({expires_on})' if expires_on else ''}"
    if remaining < 86400:
        hours = max(1, (remaining + 3599) // 3600)
        return f"Активна до {expires_on} (меньше 1 дня, осталось {hours} ч.)"
    days = remaining // 86400
    return f"Активна до {expires_on} (осталось {days} дн.)"


def subscription_status_text(days_left: int, expires_on: str, expires_unix: int = 0) -> str:
    return _remaining_label(days_left, expires_on, expires_unix)


def payment_history_text(rows: Iterable[Mapping[str, Any]]) -> str:
    lines = ["<b>История платежей</b>"]
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        provider = str(row["provider"])
        plan_id = str(row["plan_id"])
        try:
            when = datetime.fromtimestamp(int(row["created_at"])).strftime("%d.%m.%Y %H:%M")
        except (TypeError, ValueError, OSError):
            when = ""
        key = (provider, plan_id, when[:16])
        if key in seen:
            continue
        seen.add(key)
        title = PAYMENT_TITLES.get(provider, provider)
        amount = html.escape(str(row["amount"]))
        currency = html.escape(str(row["currency"]))
        status = html.escape(str(row["status"]))
        lines.append(f"• {when} — {title}, {plan_id}: {amount} {currency} [{status}]")
    if len(lines) == 1:
        lines.append("Платежей пока нет.")
    return "\n".join(lines)


def cabinet_text(
    *,
    days_left: int,
    expires_on: str,
    payments_count: int,
    referrals: int,
    promo: str,
    referral_link_value: str,
    support_url: str,
) -> str:
    lines = [
        "<b>Кабинет TASKO VPN</b>",
        subscription_status_text(days_left, expires_on),
        f"Оплаченных подписок: {payments_count}",
        f"Приглашено друзей: {referrals}",
    ]
    if promo:
        lines.append(f"Активный промокод: <code>{html.escape(promo)}</code>")
    else:
        lines.append("Промокод: не применён")
    if referral_link_value:
        lines.append(
            "\nВаша ссылка для приглашений:\n"
            f"<code>{html.escape(referral_link_value)}</code>"
        )
    if support_url:
        lines.append(f"\nПоддержка: {html.escape(support_url)}")
    return "\n".join(lines)


def referral_text(count: int, link: str, bot_username: str) -> str:
    lines = [
        "<b>Приглашения</b>",
        f"Вы пригласили: {count}",
        "За каждого друга, который купит подписку, вы получаете бонусные дни.",
    ]
    if link:
        lines.append(f"\nВаша ссылка:\n<code>{html.escape(link)}</code>")
    elif bot_username:
        lines.append(f"\nБот: @{html.escape(str(bot_username).lstrip('@'))}")
    return "\n".join(lines)


def promo_text(code: str, percent: int, bonus_days: int) -> str:
    lines = [
        "<b>Промокод применён</b>",
        f"Код: <code>{html.escape(code)}</code>",
        f"Скидка: {int(percent)}% на все тарифы.",
    ]
    if bonus_days:
        lines.append(f"Бонус: +{int(bonus_days)} дн. к подписке после оплаты.")
    lines.append("\nВыберите тариф — цена уже с учётом скидки.")
    return "\n".join(lines)


def expiry_text(days_left: int, expires_on: str) -> str:
    """Напоминание за несколько дней до конца подписки."""
    if days_left <= 1:
        head = "<b>Подписка заканчивается сегодня</b>"
    else:
        head = f"<b>Подписка заканчивается через {days_left} дн.</b>"
    tail = f" (до {expires_on})" if expires_on else ""
    return (
        f"{head}{tail}.\n\n"
        "Продлите заранее, чтобы защищённое соединение оставалось стабильным."
    )


def expired_text(expires_on: str) -> str:
    tail = f" (истекла {expires_on})" if expires_on else ""
    return (
        f"<b>Подписка закончилась</b>{tail}.\n\n"
        "Продлите её, чтобы снова подключиться к серверам TASKO VPN."
    )


def renewal_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "Продлить подписку", "callback_data": "buy:pick"}],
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
        "<code>/admin backup</code> — архив состояния файлом\n"
        "<code>/admin promo add CODE PERCENT [DAYS] [USES]</code>\n"
        "<code>/admin promo list</code>, <code>/admin promo off CODE</code>\n"
        "<code>/admin issue &lt;тариф&gt; &lt;android|ios&gt; [telegram_id]</code>\n"
        "<code>/admin revoke &lt;токен|telegram_id&gt;</code> — отозвать лицензию\n"
        f"Тарифы: {ids}"
    )


def admin_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "Сводка", "callback_data": "admin:stats"},
                {"text": "Платежи", "callback_data": "admin:payments"},
            ],
            [
                {"text": "Рассылка", "callback_data": "admin:broadcast"},
                {"text": "Выдать", "callback_data": "admin:issue"},
            ],
            [
                {"text": "Проверка", "callback_data": "admin:ping"},
                {"text": "Команды", "callback_data": "admin:help"},
            ],
            [
                {"text": "Бэкап", "callback_data": "admin:backup"},
                {"text": "Отзыв", "callback_data": "admin:revoke"},
            ],
        ]
    }


def admin_issue_keyboard(plans: Iterable[Plan], device: str = "") -> dict[str, Any]:
    """Шаг 1 мастера выдачи: тариф; шаг 2: устройство."""
    if not device:
        rows = [
            [{"text": str(plan["title"]), "callback_data": f"admin:issue:{plan['id']}"}]
            for plan in plans
        ]
    else:
        rows = [
            [
                {"text": "Android", "callback_data": f"admin:issue:{device}:android"},
                {"text": "iOS", "callback_data": f"admin:issue:{device}:ios"},
            ]
        ]
    rows.append([{"text": "Отмена", "callback_data": "admin:help"}])
    return {"inline_keyboard": rows}


def help_text(device: str, happ_url: str, incy_url: str, support_url: str = "") -> str:
    del happ_url
    tail = f"\n\nПоддержка: {html.escape(support_url)}" if support_url else ""
    if device == DEVICE_ANDROID:
        return (
            "<b>Android</b>\n\n"
            "1. Нажмите «TASKO VPN (APK)» — бот пришлёт APK файлом.\n"
            "2. Установите приложение и вставьте ссылку активации из бота.\n"
            "3. Нажмите «Подключиться».\n\n"
            "Альтернатива: INCY — импортируйте подписку из бота.\n"
            f"INCY: {incy_url}{tail}"
        )
    return (
        "<b>iPhone / iPad — только INCY</b>\n\n"
        "1. Установите INCY:\n"
        f"{incy_url}\n"
        "2. Скопируйте ссылку подписки из бота и импортируйте её в INCY.\n"
        "3. Подключитесь к серверу Auto.\n\n"
        "Другие клиенты для iOS не поддерживаются."
        f"{tail}"
    )


#: Короткие ответы на вопросы, которые чаще всего задают перед покупкой.
#: Ключ используется в callback-данных `faq:<key>`; тексты без технических деталей.
FAQ_ITEMS: dict[str, tuple[str, str]] = {
    "start": (
        "Как начать?",
        "Возьмите пробный период на 3 дня или выберите тариф, укажите "
        "устройство и сохраните ссылку активации из бота. Дальше — одно "
        "касание в приложении. Если выйдет обновление, приложение само "
        "покажет уведомление.",
    ),
    "android": (
        "Где скачать приложение?",
        "Для Android бот присылает TASKO VPN APK файлом. Для Windows, Linux и "
        "macOS используйте бесплатный открытый клиент v2rayN из публичных "
        "релизов и импортируйте подписку из бота. Фирменных настольных сборок "
        "сейчас нет.",
    ),
    "ios": (
        "Какой клиент для iPhone?",
        "Только INCY: бот пришлёт готовую подписку и ссылку на приложение. "
        "Фирменной IPA-сборки нет, поэтому мы её не обещаем.",
    ),
    "payment": (
        "Как проходит оплата?",
        "Доступны Telegram Stars, СБП, карта и криптовалюта. Данные карты "
        "хранит платёжный провайдер — бот их не видит и не сохраняет. "
        "После оплаты лицензия приходит сюда же.",
    ),
    "speed": (
        "Будет ли стабильной скорость?",
        "Сервер выбирается автоматически по минимальному пингу. "
        "Скорость не ограничиваем искусственно на стороне сервиса.",
    ),
    "devices": (
        "Сколько устройств можно подключить?",
        "Лицензия привязана к устройству: Android и iPhone — отдельные "
        "лицензии. Для второго устройства оформите доступ отдельно.",
    ),
    "renew": (
        "Как продлить подписку?",
        "Нажмите «Продлить подписку» и выберите тариф. Бот пришлёт новую "
        "ссылку — замените её в приложении. Напоминание придёт за 3 дня "
        "до окончания доступа.",
    ),
    "support": (
        "??? ????????? ? ???????????",
        "???????? ? ????????? @SKPbITb ? ?????? ????????? ? ??????? ????? ??????. "
        "?????????, ??? ?????? ????????? ????????? ???????, ? ????????????? "
        "??????????. ???? ???????? ???????? ? ??????? /help ??????? ??????? ????.",
    ),
}


def faq_text(key: str = "", support_url: str = "") -> str:
    """Список вопросов или развёрнутый ответ по ключу."""
    if key == "list" or not key:
        lines = ["<b>Вопросы и ответы</b>", "", "Выберите тему:"]
        lines.extend(f"• {question}" for question, _ in FAQ_ITEMS.values())
        if support_url:
            lines.append(f"\nПоддержка: {html.escape(support_url)}")
        return "\n".join(lines)
    item = FAQ_ITEMS.get(key)
    if item is None:
        return faq_text("", support_url)
    question, answer = item
    tail = f"\n\nПоддержка: {html.escape(support_url)}" if support_url else ""
    return f"<b>{html.escape(question)}</b>\n\n{html.escape(answer)}{tail}"


def faq_keyboard(key: str = "", support_url: str = "") -> dict[str, Any]:
    if key == "list" or not key or key not in FAQ_ITEMS:
        rows = [
            [
                {"text": question, "callback_data": f"faq:{item_key}"}
                for item_key, (question, _) in list(FAQ_ITEMS.items())[index:index + 2]
            ]
            for index in range(0, len(FAQ_ITEMS), 2)
        ]
        rows.append([{"text": "В меню", "callback_data": "menu"}])
        return {"inline_keyboard": rows}
    rows: list[list[dict[str, Any]]] = [
        [{"text": "Другие вопросы", "callback_data": "faq:list"}],
        [{"text": "Как подключиться", "callback_data": "help:pick"}],
    ]
    if support_url:
        rows.append([{"text": "Поддержка", "url": support_url}])
    rows.append([{"text": "В меню", "callback_data": "menu"}])
    return {"inline_keyboard": rows}
