# -*- coding: utf-8 -*-
"""Платёжные провайдеры ShieldVPN.

Три providers за одним интерфейсом:

* StarsProvider   — Telegram Stars (XTR), без внешнего эквайринга;
* SBPProvider     — СБП/карты через YooKassa;
* CryptoProvider  — TON/USDT через Crypto Pay (@CryptoBot).

Всё на стандартной библиотеке: бот работает одним процессом на бесплатном
хосте, без aiogram/FastAPI и без отдельной БД-службы. `sqlite3` даёт
атомарную идемпотентность (UNIQUE(provider, external_id)), а вебхуки
дополнительно перепроверяются запросом к API провайдера — подделать оплату
нельзя даже если злоумышленник знает номер счёта.

Публичный вебхук необязателен: те же статусы опрашиваются из цикла бота,
а кнопка «Проверить оплату» работает сразу после оплаты.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, Callable

logger = logging.getLogger("shieldvpn.payments")


class WebhookRejected(Exception):
    """Подпись/секрет вебхука не сошлись — ответ 401, скрываем причину."""


@dataclass
class PaymentResult:
    row_id: int
    external_id: str
    url: str = ""
    amount: str = ""
    currency: str = ""
    duplicate: bool = False


@dataclass
class WebhookEvent:
    external_id: str
    status: str  # paid | canceled | pending
    amount: str = ""
    currency: str = ""


def _json_request(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


class PaymentStore:
    """Транзакционный журнал платежей и админ-идентификаторов."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                external_id TEXT NOT NULL,
                plan_id TEXT NOT NULL,
                device TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                payload TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                UNIQUE(provider, external_id)
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_id INTEGER,
                event TEXT NOT NULL,
                data TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS admins (
                telegram_id INTEGER PRIMARY KEY,
                added_at INTEGER NOT NULL
            )
            """
        )
        self.conn.commit()

    def create(
        self,
        provider: str,
        external_id: str,
        plan_id: str,
        device: str,
        chat_id: int,
        user_id: int,
        amount: str,
        currency: str,
        status: str = "pending",
        payload: str = "",
    ) -> PaymentResult:
        now = int(time.time())
        cursor = self.conn.execute(
            """INSERT OR IGNORE INTO payments
               (provider, external_id, plan_id, device, chat_id, user_id,
                amount, currency, status, payload, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                provider,
                str(external_id),
                plan_id,
                device,
                int(chat_id),
                int(user_id),
                str(amount),
                str(currency),
                status,
                payload,
                now,
                now,
            ),
        )
        self.conn.commit()
        if cursor.rowcount:
            return PaymentResult(
                cursor.lastrowid, str(external_id), amount=str(amount), currency=str(currency)
            )
        row = self.find_by_external(provider, str(external_id))
        return PaymentResult(
            int(row["id"]),
            str(row["external_id"]),
            amount=str(row["amount"]),
            currency=str(row["currency"]),
            duplicate=True,
        )

    def find_by_external(self, provider: str, external_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM payments WHERE provider=? AND external_id=?",
            (provider, str(external_id)),
        ).fetchone()

    def get(self, row_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM payments WHERE id=?", (int(row_id),)).fetchone()

    def find_pending_stars(self, chat_id: int, plan_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """SELECT * FROM payments
               WHERE provider='stars' AND status='pending' AND chat_id=? AND plan_id=?
               ORDER BY id DESC LIMIT 1""",
            (int(chat_id), plan_id),
        ).fetchone()

    def set_external(self, row_id: int, external_id: str) -> None:
        self.conn.execute(
            "UPDATE payments SET external_id=?, updated_at=? WHERE id=?",
            (str(external_id), int(time.time()), int(row_id)),
        )
        self.conn.commit()

    def set_status(self, row_id: int, status: str) -> None:
        self.conn.execute(
            "UPDATE payments SET status=?, updated_at=? WHERE id=?",
            (status, int(time.time()), int(row_id)),
        )
        self.conn.commit()

    def mark_paid(self, row_id: int, external_id: str | None = None) -> bool:
        """Атомарно переводит счёт в paid. True — это первое подтверждение."""
        now = int(time.time())
        if external_id:
            cursor = self.conn.execute(
                """UPDATE payments SET status='paid', external_id=?, updated_at=?
                   WHERE id=? AND status!='paid'""",
                (str(external_id), now, int(row_id)),
            )
        else:
            cursor = self.conn.execute(
                """UPDATE payments SET status='paid', updated_at=?
                   WHERE id=? AND status!='paid'""",
                (now, int(row_id)),
            )
        self.conn.commit()
        return cursor.rowcount > 0

    def pending(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT * FROM payments WHERE status='pending' AND provider!='stars'
               ORDER BY id LIMIT ?""",
            (int(limit),),
        ).fetchall()

    def recent(self, limit: int = 10) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM payments ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()

    def stats(self) -> dict[str, Any]:
        counts = {
            row["status"]: row["n"]
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM payments GROUP BY status"
            ).fetchall()
        }
        by_provider = {
            row["provider"]: row["n"]
            for row in self.conn.execute(
                "SELECT provider, COUNT(*) AS n FROM payments GROUP BY provider"
            ).fetchall()
        }
        revenue: dict[str, float] = {}
        for row in self.conn.execute(
            "SELECT provider, amount FROM payments WHERE status='paid'"
        ).fetchall():
            try:
                revenue[row["provider"]] = revenue.get(row["provider"], 0.0) + float(row["amount"])
            except (TypeError, ValueError):
                pass
        return {"counts": counts, "providers": by_provider, "revenue": revenue}

    def log(self, row_id: int | None, event: str, data: str = "") -> None:
        self.conn.execute(
            "INSERT INTO events(payment_id, event, data, created_at) VALUES (?, ?, ?, ?)",
            (row_id, str(event), str(data)[:500], int(time.time())),
        )
        self.conn.commit()

    def admins(self) -> list[int]:
        return [
            int(row["telegram_id"])
            for row in self.conn.execute("SELECT telegram_id FROM admins").fetchall()
        ]

    def is_admin(self, telegram_id: int) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM admins WHERE telegram_id=?", (int(telegram_id),)
            ).fetchone()
            is not None
        )

    def add_admin(self, telegram_id: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO admins(telegram_id, added_at) VALUES (?, ?)",
            (int(telegram_id), int(time.time())),
        )
        self.conn.commit()


class PaymentProvider:
    """Единый интерфейс: создать счёт, проверить статус, принять вебхук."""

    name = "base"

    def __init__(self, store: PaymentStore, config: dict[str, Any]) -> None:
        self.store = store
        self.config = config

    def configured(self) -> bool:
        return False

    def matches(self, path: str) -> bool:
        return False

    def create_payment(
        self,
        plan: dict[str, Any],
        device: str,
        chat_id: int,
        user_id: int,
    ) -> PaymentResult:
        raise NotImplementedError

    def check_status(self, external_id: str) -> str:
        return "pending"

    def handle_webhook(
        self, path: str, headers: Any, body: bytes
    ) -> WebhookEvent | None:
        return None


class StarsProvider(PaymentProvider):
    """Telegram Stars: счёт уходит sendInvoice, подтверждение — в апдейте."""

    name = "stars"

    def __init__(
        self,
        store: PaymentStore,
        config: dict[str, Any],
        send_invoice: Callable[[dict[str, Any]], Any],
    ) -> None:
        super().__init__(store, config)
        self.send_invoice = send_invoice

    def configured(self) -> bool:
        return True

    def create_payment(self, plan, device, chat_id, user_id) -> PaymentResult:
        try:
            from .core import device_title, payment_payload
        except ImportError:  # запуск как скрипт
            from core import device_title, payment_payload  # type: ignore[no-redef]

        stars = int(plan.get("price_stars") or 1)
        external_id = f"invoice-{chat_id}-{plan['id']}-{int(time.time() * 1000)}"
        result = self.store.create(
            self.name,
            external_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            str(stars),
            "XTR",
            payload=payment_payload(str(plan["id"]), device, chat_id),
        )
        self.send_invoice(
            {
                "chat_id": chat_id,
                "title": f"ShieldVPN — {plan['title']}",
                "description": (
                    f"Доступ на {plan['days']} дней для {device_title(device)}. "
                    "Обход DPI для YouTube и автовыбор серверов."
                ),
                "payload": payment_payload(str(plan["id"]), device, chat_id),
                "currency": "XTR",
                "prices": [{"label": str(plan["title"]), "amount": stars}],
            }
        )
        return result


YOOKASSA_NETWORKS = (
    "185.71.76.0/27",
    "185.71.77.0/27",
    "77.75.153.0/25",
    "77.75.154.128/25",
    "77.75.156.11/32",
    "77.75.156.35/32",
    "2a02:5180::/32",
)


class SBPProvider(PaymentProvider):
    """СБП и карты через YooKassa.

    У YooKassa нет HMAC-подписи вебхука: подлинность подтверждается
    переспросом статуса у API (и, опционально, списком IP). Только совпадение
    суммы, валюты и `succeeded` открывает лицензию.
    """

    name = "sbp"

    def __init__(self, store: PaymentStore, config: dict[str, Any]) -> None:
        super().__init__(store, config)
        self.shop_id = str(config.get("yookassa_shop_id") or "")
        self.secret = str(config.get("yookassa_secret") or "")
        self.ip_check = str(config.get("yookassa_ip_check") or "").lower() in (
            "1",
            "true",
            "yes",
        )
        self.return_url = str(config.get("return_url") or "https://t.me/taskovpnbot")
        self.api_url = str(config.get("yookassa_api_url") or "https://api.yookassa.ru/v3")

    def configured(self) -> bool:
        return bool(self.shop_id and self.secret)

    def _headers(self, idempotence_key: str = "") -> dict[str, str]:
        basic = base64.b64encode(f"{self.shop_id}:{self.secret}".encode()).decode()
        headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
        }
        if idempotence_key:
            headers["Idempotence-Key"] = idempotence_key
        return headers

    def matches(self, path: str) -> bool:
        return path.rstrip("/") in ("/webhook/yookassa", "/webhook/sbp")

    def create_payment(self, plan, device, chat_id, user_id) -> PaymentResult:
        price = int(plan.get("price_rub") or 0)
        key = hashlib.sha256(
            f"sbp|{plan['id']}|{device}|{int(user_id)}|{int(time.time() // 86400)}".encode()
        ).hexdigest()
        response = _json_request(
            f"{self.api_url}/payments",
            method="POST",
            headers=self._headers(key),
            body={
                "amount": {"value": f"{price}.00", "currency": "RUB"},
                "payment_method_data": {"type": "sbp"},
                "capture": True,
                "confirmation": {"type": "redirect", "return_url": self.return_url},
                "description": f"ShieldVPN — {plan['title']}",
                "metadata": {
                    "plan": str(plan["id"]),
                    "device": device,
                    "user_id": str(int(user_id)),
                },
            },
        )
        payment_id = str(response.get("id") or "")
        if not payment_id:
            raise RuntimeError("YooKassa вернула ответ без id платежа")
        url = str(((response.get("confirmation") or {}).get("confirmation_url")) or "")
        result = self.store.create(
            self.name,
            payment_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            str(price),
            "RUB",
        )
        self.store.log(result.row_id, "created", payment_id)
        return PaymentResult(result.row_id, payment_id, url, str(price), "RUB", result.duplicate)

    def check_status(self, external_id: str) -> str:
        try:
            response = _json_request(
                f"{self.api_url}/payments/{urllib.parse.quote(external_id, safe='')}",
                headers=self._headers(),
            )
        except RuntimeError as exc:
            logger.warning("YooKassa status %s: %s", external_id, exc)
            return "pending"
        status = str(response.get("status") or "")
        if status == "succeeded":
            return "paid"
        if status in ("canceled", "refunded"):
            return "canceled"
        return "pending"

    def handle_webhook(self, path, headers, body) -> WebhookEvent | None:
        if self.ip_check:
            import ipaddress

            raw_ip = str(
                headers.get("X-Shield-Client-IP")
                or str(headers.get("X-Forwarded-For") or "").split(",", 1)[0].strip()
                or ""
            )
            try:
                address = ipaddress.ip_address(raw_ip)
            except ValueError:
                raise WebhookRejected("missing client ip") from None
            if not any(
                address in ipaddress.ip_network(network) for network in YOOKASSA_NETWORKS
            ):
                logger.warning("YooKassa: вебхук не из сети эквайера: %s", raw_ip)
                raise WebhookRejected("bad source ip")
        try:
            notification = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        event = str(notification.get("event") or "")
        if not event.startswith("payment."):
            return None
        payment_id = str(((notification.get("object") or {}).get("id")) or "")
        if not payment_id:
            return None
        status = self.check_status(payment_id)
        if status == "pending":
            return None
        row = self.store.find_by_external(self.name, payment_id)
        amount = str(row["amount"]) if row else ""
        if row and status == "paid":
            # Подмена суммы исключена: получаем её из API, а не из вебхука.
            try:
                actual = _json_request(
                    f"{self.api_url}/payments/{urllib.parse.quote(payment_id, safe='')}",
                    headers=self._headers(),
                )
                real_amount = str(((actual.get("amount") or {}).get("value")) or "")
                real_currency = str(((actual.get("amount") or {}).get("currency")) or "RUB")
                if abs(float(real_amount) - float(amount)) > 0.01 or real_currency != "RUB":
                    logger.warning("YooKassa: сумма платежа %s не совпала", payment_id)
                    return None
            except (RuntimeError, TypeError, ValueError) as exc:
                logger.warning("YooKassa: не удалось перепроверить сумму: %s", exc)
                return None
        return WebhookEvent(payment_id, status, amount, "RUB")


class CryptoProvider(PaymentProvider):
    """Crypto Pay API (@CryptoBot): счёт в USDT/TON.

    Официальный формат ответа — ``{"ok": true, "result": ...}``; база
    ``https://pay.crypt.bot/api``. Вебхук подписывается HMAC-SHA256 с ключом
    ``SHA256(token)`` по сырому телу запроса. Секретный путь — дополнительная,
    но не единственная проверка: без подписи вебхук не принимается.
    """

    name = "crypto"

    def __init__(self, store: PaymentStore, config: dict[str, Any]) -> None:
        super().__init__(store, config)
        self.token = str(config.get("cryptobot_token") or "")
        self.asset = str(config.get("crypto_asset") or "USDT").upper()
        self.fallback_rate = float(config.get("usdt_rub_rate") or 95.0)
        self.api_url = str(config.get("cryptobot_api_url") or "https://pay.crypt.bot/api")
        self.secret_path = hashlib.sha256(self.token.encode()).hexdigest() if self.token else ""

    def configured(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        return {
            "Crypto-Pay-API-Token": self.token,
            "Content-Type": "application/json",
        }

    def matches(self, path: str) -> bool:
        return path.startswith("/webhook/cryptobot/")

    def _call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.api_url.rstrip('/')}/{method}"
        response = _json_request(
            url,
            method="POST" if params is not None else "GET",
            headers=self._headers(),
            body=params,
        )
        if not response.get("ok"):
            raise RuntimeError(str(response.get("error") or "Crypto Pay отказал"))
        return response.get("result")

    def _rub_to_asset(self, rub: int) -> str:
        rate = self.fallback_rate
        if self.asset == "USDT":
            try:
                result = self._call(
                    "getExchangeRate", {"asset_from": "USDT", "asset_to": "RUB"}
                )
                if isinstance(result, list) and result:
                    result = result[0]
                found = float((result or {}).get("rate") or 0)
                if found > 0:
                    rate = found
            except (RuntimeError, TypeError, ValueError, AttributeError) as exc:
                logger.warning("курс USDT не получен, использую резервный: %s", exc)
        else:
            # Для TON курс задаётся явно: TON_RUB_RATE.
            rate = float(self.config.get("ton_rub_rate") or 350.0)
        return f"{max(rub / rate, 0.01):.2f}"

    def create_payment(self, plan, device, chat_id, user_id) -> PaymentResult:
        try:
            from .core import payment_payload
        except ImportError:  # запуск как скрипт
            from core import payment_payload  # type: ignore[no-redef]

        amount = self._rub_to_asset(int(plan.get("price_rub") or 0))
        result = self._call(
            "createInvoice",
            {
                "asset": self.asset,
                "amount": amount,
                "description": f"ShieldVPN — {plan['title']}",
                "payload": payment_payload(str(plan["id"]), device, chat_id),
                "expires_in": 3600,
                "allow_comments": False,
                "allow_anonymous": True,
            },
        )
        result = result if isinstance(result, dict) else {}
        invoice_id = str(result.get("invoice_id") or "")
        if not invoice_id:
            raise RuntimeError("Crypto Pay вернула ответ без invoice_id")
        # `pay_url` устарел: актуальны bot_invoice_url / mini_app_invoice_url.
        url = str(
            result.get("bot_invoice_url")
            or result.get("mini_app_invoice_url")
            or result.get("web_app_invoice_url")
            or ""
        )
        payment = self.store.create(
            self.name, invoice_id, str(plan["id"]), device, chat_id, user_id, amount, self.asset
        )
        self.store.log(payment.row_id, "created", invoice_id)
        return PaymentResult(
            payment.row_id, invoice_id, url, amount, self.asset, payment.duplicate
        )

    def _invoice(self, invoice_id: str) -> dict[str, Any] | None:
        try:
            result = self._call("getInvoices", {"invoice_ids": invoice_id})
        except RuntimeError as exc:
            logger.warning("Crypto Pay status %s: %s", invoice_id, exc)
            return None
        items = (result or {}).get("items") or [] if isinstance(result, dict) else []
        if not isinstance(items, list) or not items:
            return None
        return items[0] if isinstance(items[0], dict) else None

    def check_status(self, external_id: str) -> str:
        invoice = self._invoice(external_id)
        if not invoice:
            return "pending"
        status = str(invoice.get("status") or "")
        if status == "paid":
            return "paid"
        if status in ("expired", "refunded"):
            return "canceled"
        return "pending"

    def handle_webhook(self, path, headers, body) -> WebhookEvent | None:
        import hmac

        supplied = path.rsplit("/", 1)[-1]
        if not self.secret_path or not hmac_equal(supplied, self.secret_path):
            logger.warning("Crypto Pay: неверный секретный путь вебхука")
            raise WebhookRejected("bad path")
        signature = str(headers.get("crypto-pay-api-signature") or "")
        if not signature:
            logger.warning("Crypto Pay: нет подписи вебхука")
            raise WebhookRejected("missing signature")
        expected = hmac.new(
            hashlib.sha256(self.token.encode()).digest(), body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            logger.warning("Crypto Pay: подпись вебхука не совпала")
            raise WebhookRejected("bad signature")
        try:
            notification = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        event_type = str(
            notification.get("update_type")
            or notification.get("event_type")
            or notification.get("type")
            or ""
        )
        if event_type != "invoice_paid":
            return None
        obj = notification.get("payload") or notification.get("object") or notification
        invoice_id = str(obj.get("invoice_id") or "") if isinstance(obj, dict) else ""
        if not invoice_id:
            return None
        status = self.check_status(invoice_id)
        if status != "paid":
            return None
        row = self.store.find_by_external(self.name, invoice_id)
        if not row:
            return None  # неизвестный счёт: 200, чтобы Crypto Pay не ретраил
        invoice = self._invoice(invoice_id) or {}
        expected_amount = str(row["amount"])
        actual = str(invoice.get("amount") or "")
        try:
            if actual and abs(float(actual) - float(expected_amount)) > 0.01:
                logger.warning("Crypto Pay: сумма инвойса %s не совпала", invoice_id)
                return None
        except ValueError:
            return None
        return WebhookEvent(invoice_id, "paid", actual or expected_amount, str(row["currency"]))


def hmac_equal(left: str, right: str) -> bool:
    """Сравнение секретов без утечки по времени ответа."""
    import hmac

    return hmac.compare_digest(str(left), str(right))


def make_webhook_server(bot: Any, host: str, port: int) -> ThreadingHTTPServer:
    """Минимальный HTTP-сервер только для вебхуков и healthcheck'а."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "ShieldVPN/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:
            logger.debug("webhook %s: " + fmt, self.address_string(), *args)

        def _reply(self, status: int, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] == "/healthz":
                self._reply(200, '{"status":"ok"}')
            else:
                self._reply(404, '{"error":"not found"}')

        def do_POST(self) -> None:  # noqa: N802
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            body = self.rfile.read(min(length, 1024 * 1024))
            self.headers["X-Shield-Client-IP"] = self.client_address[0]
            status, text = bot.handle_webhook(self.path.split("?", 1)[0], self.headers, body)
            self._reply(status, text)

    server = ThreadingHTTPServer((host, port), Handler)
    thread = Thread(target=server.serve_forever, name="shield-webhooks", daemon=True)
    thread.start()
    return server
