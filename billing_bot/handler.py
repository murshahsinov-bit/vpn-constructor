# -*- coding: utf-8 -*-
"""Telegram-бот продаж ShieldVPN.

Работает на длинном опросе `getUpdates`. Оплата — Telegram Stars (``XTR``),
СБП через YooKassa, карты через WATA и USDT/TON через Crypto Pay; статус
счетов проверяется через API провайдеров, а вебхуки (при наличии домена)
только ускоряют выдачу.

Поток:
    /start → «Пробный период» или «Купить» → Android / iPhone → тариф →
    выбор способа оплаты → подтверждение → лицензия воркера → ссылка активации.

Тарифы и лицензии выдаёт воркер: у бота нет ни `LICENSE_SECRET`, ни своей базы.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:  # запуск как пакет: python -m billing_bot.handler
    from .core import (
        DEVICE_ANDROID,
        activation_url,
        admin_help_text,
        expired_text,
        expiry_text,
        no_subscription_text,
        renewal_keyboard,
        DEVICE_IOS,
        device_keyboard,
        device_title,
        help_text,
        license_text,
        main_keyboard,
        admin_keyboard,
        check_keyboard,
        client_keyboard,
        incy_caveat,
        license_keyboard,
        parse_callback,
        parse_pay_callback,
        payment_link_keyboard,
        payment_method_keyboard,
        platform_text,
        PAY_CRYPTO,
        PAY_SBP,
        PAY_STARS,
        PAY_WATA,
        PAYMENT_TITLES,
        parse_payment_payload,
        parse_plan_callback,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        start_text,
        trial_used_keyboard,
    )
    from .payments import (
        CryptoProvider,
        PaymentProvider,
        PaymentStore,
        SBPProvider,
        StarsProvider,
        WataProvider,
        WebhookEvent,
        WebhookRejected,
        make_webhook_server,
    )
    from .worker_client import WorkerClient, WorkerError
except ImportError:  # запуск как скрипт: python billing_bot/handler.py
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from core import (  # type: ignore[no-redef]
        DEVICE_ANDROID,
        activation_url,
        admin_help_text,
        expired_text,
        expiry_text,
        no_subscription_text,
        renewal_keyboard,
        DEVICE_IOS,
        device_keyboard,
        device_title,
        help_text,
        license_text,
        main_keyboard,
        admin_keyboard,
        check_keyboard,
        client_keyboard,
        incy_caveat,
        license_keyboard,
        parse_callback,
        parse_pay_callback,
        payment_link_keyboard,
        payment_method_keyboard,
        platform_text,
        PAY_CRYPTO,
        PAY_SBP,
        PAY_STARS,
        PAY_WATA,
        PAYMENT_TITLES,
        parse_payment_payload,
        parse_plan_callback,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        start_text,
        trial_used_keyboard,
    )
    from payments import (  # type: ignore[no-redef]
        CryptoProvider,
        PaymentProvider,
        PaymentStore,
        SBPProvider,
        StarsProvider,
        WataProvider,
        WebhookEvent,
        WebhookRejected,
        make_webhook_server,
    )
    from worker_client import WorkerClient, WorkerError  # type: ignore[no-redef]

logger = logging.getLogger("shieldvpn.billing_bot")

TELEGRAM_API = "https://api.telegram.org"
LICENSE_RE = re.compile(r"SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _apk_path_from_env() -> Path:
    """APK лежит рядом с воркером; ссылку на скачивание не используем."""
    configured = os.getenv("APK_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parent.parent / "assets" / "ShieldVPN.apk"


def _retry_worker(call: Any, attempts: int = 3) -> Any:
    """Повторяет запрос к воркеру, если он ещё просыпается (503/сеть)."""
    delay = 2
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except WorkerError as exc:
            transient = exc.status == 0 or exc.status >= 500
            if attempt == attempts or not transient:
                raise
            logger.warning("воркер недоступен (попытка %s/%s): %s", attempt, attempts, exc)
            time.sleep(delay)
            delay = min(delay * 2, 10)
    raise RuntimeError("unreachable")

#: Тарифы, если воркер ещё не ответил (сразу после старта).
FALLBACK_PLANS: tuple[dict[str, Any], ...] = (
    {"id": "m1", "days": 30, "price_rub": 149, "title": "1 месяц", "price_stars": 111},
    {"id": "m3", "days": 90, "price_rub": 349, "title": "3 месяца", "price_stars": 259},
    {"id": "m12", "days": 365, "price_rub": 990, "title": "12 месяцев", "price_stars": 734},
)


class TelegramError(RuntimeError):
    pass


class BillingBot:
    def __init__(
        self,
        token: str,
        worker: WorkerClient,
        public_base_url: str,
        apk_path: Path | None,
        happ_url: str,
        incy_url: str,
        support_url: str = "",
        processed_path: Path | None = None,
        admin_telegram_id: int = 0,
        licenses_path: Path | None = None,
        pending_path: Path | None = None,
        payments_db_path: Path | str | None = None,
        webhook_config: dict[str, Any] | None = None,
    ) -> None:
        self.token = token
        self.worker = worker
        self.public_base_url = public_base_url.rstrip("/")
        self.apk_path = Path(apk_path) if apk_path else None
        self.happ_url = happ_url
        self.incy_url = incy_url
        self.support_url = support_url
        self.processed_path = processed_path
        self.admin_telegram_id = admin_telegram_id
        self.licenses_path = licenses_path
        self.pending_path = pending_path
        self.plans: list[dict[str, Any]] = [dict(plan) for plan in FALLBACK_PLANS]
        self.trial_days = 3
        self._plans_fetched_at = 0.0
        self._processed: set[str] = set()
        self._licenses: dict[str, dict[str, Any]] = {}
        self._pending: dict[str, dict[str, Any]] = {}
        self._pending_checked_at = 0.0
        self._reminder_days = _env_int("REMINDER_DAYS", 3)
        self._reminder_interval = _env_int("REMINDER_INTERVAL_HOURS", 6) * 3600
        self._reminded_at = 0.0
        self._load_processed()
        self._load_licenses()
        self._load_pending()

        self.store = PaymentStore(payments_db_path or ":memory:")
        self._webhook_config = dict(webhook_config or {})
        self._webhook_server = None
        self._awaiting_broadcast: set[int] = set()
        saved_admins = self.store.admins()
        if not self.admin_telegram_id and saved_admins:
            self.admin_telegram_id = saved_admins[0]
        self.providers: dict[str, PaymentProvider] = {
            PAY_STARS: StarsProvider(
                self.store, self._webhook_config, lambda payload: self.api("sendInvoice", payload)
            ),
            PAY_SBP: SBPProvider(self.store, self._webhook_config),
            PAY_CRYPTO: CryptoProvider(self.store, self._webhook_config),
            PAY_WATA: WataProvider(self.store, self._webhook_config),
        }

    # ------------------------------------------------------------------ API

    def api(self, method: str, payload: dict[str, Any]) -> Any:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{TELEGRAM_API}/bot{self.token}/{method}",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # Telegram кладёт описание в тело
            description = ""
            try:
                payload = json.loads(exc.read().decode("utf-8"))
                description = str(payload.get("description") or "")
            except Exception:
                pass
            raise TelegramError(f"{method}: HTTP {exc.code} {description}") from exc
        except Exception as exc:  # сеть: ошибки парсить нечего
            raise TelegramError(f"{method}: {exc}") from exc
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body.get("result")

    def api_document(
        self,
        chat_id: int,
        path: Path,
        caption: str,
        keyboard: dict[str, Any] | None = None,
    ) -> None:
        """Отправить APK именно файлом: без ссылки и внешнего хостинга."""
        if not path.is_file():
            raise TelegramError(f"APK не найден: {path.name}")
        boundary = f"----shieldvpn{secrets.token_hex(12)}"
        chunks: list[bytes] = []

        def add_field(name: str, value: Any) -> None:
            if isinstance(value, str):
                encoded = value.encode("utf-8")
            else:
                encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            )
            chunks.append(encoded + b"\r\n")

        add_field("chat_id", str(chat_id))
        add_field("caption", caption)
        add_field("parse_mode", "HTML")
        if keyboard:
            add_field("reply_markup", keyboard)
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            (
                f'Content-Disposition: form-data; name="document"; filename="{path.name}"\r\n'
                "Content-Type: application/vnd.android.package-archive\r\n\r\n"
            ).encode()
        )
        chunks.append(path.read_bytes())
        chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())

        request = urllib.request.Request(
            f"{TELEGRAM_API}/bot{self.token}/sendDocument",
            data=b"".join(chunks),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            description = ""
            try:
                description = str(json.loads(exc.read().decode("utf-8")).get("description") or "")
            except Exception:
                pass
            raise TelegramError(f"sendDocument: HTTP {exc.code} {description}") from exc
        except Exception as exc:
            # В исключении может быть URL с токеном — наружу только тип ошибки.
            raise TelegramError(f"sendDocument: {type(exc).__name__}") from exc
        if not body.get("ok"):
            raise TelegramError(f"sendDocument: {body.get('description')}")

    # ------------------------------------------------------------------ plans

    def refresh_plans(self, force: bool = False) -> None:
        if not force and time.time() - self._plans_fetched_at < 3600:
            return
        try:
            payload = self.worker.plans()
        except WorkerError as exc:
            logger.warning("тарифы не получены, работаю на локальной копии: %s", exc)
            return
        plans = payload.get("plans")
        if isinstance(plans, list) and plans:
            self.plans = [plan for plan in plans if isinstance(plan, dict)]
            self.trial_days = int(payload.get("trial_days") or 3)
            self._plans_fetched_at = time.time()

    def plan(self, plan_id: str) -> dict[str, Any] | None:
        found = plan_by_id(self.plans, plan_id)
        return dict(found) if found else None

    # ------------------------------------------------------------- idempotency

    def _load_processed(self) -> None:
        if not self.processed_path or not self.processed_path.exists():
            return
        try:
            data = json.loads(self.processed_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, list):
            self._processed = {str(item) for item in data}

    def _load_licenses(self) -> None:
        if not self.licenses_path or not self.licenses_path.exists():
            return
        try:
            data = json.loads(self.licenses_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._licenses = {
                str(key): value
                for key, value in data.items()
                if isinstance(value, dict) and value.get("token")
            }

    def _save_licenses(self) -> None:
        if not self.licenses_path:
            return
        try:
            self.licenses_path.parent.mkdir(parents=True, exist_ok=True)
            self.licenses_path.write_text(
                json.dumps(self._licenses, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("не удалось сохранить лицензии аккаунтов: %s", exc)

    def _remember_license(self, user_id: int, info: dict[str, Any], device: str) -> None:
        """Последняя лицензия аккаунта: кнопка «Моя подписка» отдаёт её без воркера."""
        token = _token_from(info)
        if not user_id or not token or not self.licenses_path:
            return
        previous = self._licenses.get(str(user_id)) or {}
        self._licenses[str(user_id)] = {
            "token": token,
            "device": device,
            "expires_on": str(info.get("expires_on") or ""),
            "days_left": int(info.get("days_left") or 0),
            # Напоминание привязано к дате окончания: продление её меняет,
            # поэтому новое уведомление уйдёт уже про новый срок.
            "reminded_for": str(previous.get("reminded_for") or "")
            if previous.get("token") == token
            else "",
        }
        self._save_licenses()

    # ---------------------------------------------------------------- reminders

    def send_expiry_reminders(self, force: bool = False) -> int:
        """Напоминает о конце подписки, по одному разу на каждую дату окончания.

        Вызывается из цикла long polling, поэтому сеть опрашивается не чаще
        `REMINDER_INTERVAL_HOURS` (по умолчанию раз в 6 часов).
        """
        now = time.time()
        if not force and now - self._reminded_at < self._reminder_interval:
            return 0
        self._reminded_at = now
        if not self._licenses:
            return 0

        sent = 0
        for raw_id, entry in list(self._licenses.items()):
            try:
                chat_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            token = str(entry.get("token") or "")
            if chat_id <= 0 or not token:
                continue

            expires_on = str(entry.get("expires_on") or "")
            days_left = 0
            kind = "expiry"
            try:
                info = self.worker.license_info(token)
            except WorkerError as exc:
                if exc.status != 403:  # воркер недоступен: попробуем в следующий раз
                    logger.warning("напоминание %s отложено: %s", chat_id, exc)
                    continue
                kind = "expired"
            else:
                days_left = int(info.get("days_left") or 0)
                expires_on = str(info.get("expires_on") or expires_on)
                if days_left > self._reminder_days:
                    continue

            marker = f"{kind}:{expires_on}"
            if entry.get("reminded_for") == marker:
                continue
            text = expired_text(expires_on) if kind == "expired" else expiry_text(days_left, expires_on)
            try:
                self._send(chat_id, text, renewal_keyboard())
            except TelegramError as exc:
                logger.warning("напоминание %s не отправлено: %s", chat_id, exc)
                continue
            entry["reminded_for"] = marker
            sent += 1

        if sent:
            self._save_licenses()
        return sent

    def _mark_processed(self, charge_id: str) -> bool:
        """True — платёж ещё не обрабатывался."""
        if not charge_id or charge_id in self._processed:
            return False
        self._processed.add(charge_id)
        if self.processed_path:
            try:
                self.processed_path.parent.mkdir(parents=True, exist_ok=True)
                self.processed_path.write_text(
                    json.dumps(sorted(self._processed)), encoding="utf-8"
                )
            except OSError as exc:
                logger.warning("не удалось сохранить список платежей: %s", exc)
        return True

    def _load_pending(self) -> None:
        if not self.pending_path or not self.pending_path.exists():
            return
        try:
            data = json.loads(self.pending_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._pending = {
                str(key): value
                for key, value in data.items()
                if isinstance(value, dict)
            }

    def _save_pending(self) -> None:
        if not self.pending_path:
            return
        try:
            self.pending_path.parent.mkdir(parents=True, exist_ok=True)
            self.pending_path.write_text(
                json.dumps(self._pending, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("не удалось сохранить очередь платежей: %s", exc)

    def _queue_payment(
        self,
        charge_id: str,
        plan_id: str,
        device: str,
        chat_id: int,
        buyer_id: int,
    ) -> None:
        self._pending[charge_id] = {
            "plan": plan_id,
            "device": device,
            "chat_id": chat_id,
            "buyer_id": buyer_id,
            "attempts": 0,
            "created_at": int(time.time()),
        }
        self._save_pending()

    def _fulfill_pending(self, force: bool = False) -> int:
        """Выдаёт лицензии по оплаченным счетам, которые не удалось выдать сразу.

        Воркер на бесплатном Netrun засыпает без трафика и на первый запрос
        отвечает 503. Платёж нельзя терять: он лежит в `pending.json`, пока
        воркер не проснётся, а пользователь получает лицензию без поддержки.
        """
        if not self._pending:
            return 0
        now = time.time()
        if not force and now - self._pending_checked_at < 15:
            return 0
        self._pending_checked_at = now

        delivered = 0
        for charge_id, entry in list(self._pending.items()):
            plan_id = str(entry.get("plan") or "")
            device = str(entry.get("device") or DEVICE_ANDROID)
            if device not in (DEVICE_ANDROID, DEVICE_IOS):
                device = DEVICE_ANDROID
            chat_id = int(entry.get("chat_id") or 0)
            buyer_id = int(entry.get("buyer_id") or 0)
            try:
                info = self.worker.issue(plan_id, device)
            except WorkerError as exc:
                if exc.status == 0 or exc.status >= 500:
                    entry["attempts"] = int(entry.get("attempts") or 0) + 1
                    entry["last_error"] = str(exc)[:200]
                    logger.warning("платёж %s ждёт воркер: %s", charge_id, exc)
                    continue
                logger.error("платёж %s: постоянная ошибка: %s", charge_id, exc)
                if chat_id:
                    self._send(
                        chat_id,
                        "Оплата получена, но тариф не выдаётся. Напишите в поддержку.\n"
                        f"Номер платежа: <code>{html.escape(charge_id)}</code>",
                    )
                self._pending.pop(charge_id, None)
                continue

            token = _token_from(info)
            if not token:
                entry["attempts"] = int(entry.get("attempts") or 0) + 1
                entry["last_error"] = "worker returned no licence"
                logger.error("платёж %s: воркер не вернул лицензию", charge_id)
                continue
            if chat_id:
                self._send_license(chat_id, token, info, device, buyer_id)
            self._pending.pop(charge_id, None)
            delivered += 1
            logger.info("платёж %s выдан (попыток: %s)", charge_id, entry.get("attempts"))

        self._save_pending()
        return delivered

    # ---------------------------------------------------------------- polling

    def run(self) -> None:
        self.refresh_plans(force=True)
        self.start_webhook_server()
        offset = 0
        logger.info("бот запущен, ожидаю сообщения")
        while True:
            try:
                self.send_expiry_reminders()
            except Exception:  # напоминания не должны мешать приёму сообщений
                logger.exception("не удалось отправить напоминания")
            try:
                self._fulfill_pending()
            except Exception:  # незавершённые платежи переживут сбой
                logger.exception("не удалось обработать очередь платежей")
            try:
                self.poll_provider_payments()
            except Exception:  # вебхук может не прийти — статус опрашиваем сами
                logger.exception("не удалось опросить платёжные провайдеры")
            try:
                result = self.api(
                    "getUpdates",
                    {
                        "offset": offset,
                        "timeout": 25,
                        "allowed_updates": [
                            "message",
                            "callback_query",
                            "pre_checkout_query",
                        ],
                    },
                )
            except TelegramError as exc:
                logger.warning("getUpdates: %s", exc)
                time.sleep(3)
                continue

            updates = result if isinstance(result, list) else []
            for update in updates:
                offset = int(update.get("update_id", offset)) + 1
                try:
                    self.handle_update(update)
                except Exception:  # один битый апдейт не должен ронять бота
                    logger.exception("update %s failed", update.get("update_id"))

    # --------------------------------------------------------------- payments

    def start_webhook_server(self) -> None:
        if self._webhook_server is not None or not self._webhook_config.get("webhook_enabled"):
            return
        host = str(self._webhook_config.get("webhook_host") or "0.0.0.0")
        try:
            port = int(self._webhook_config.get("webhook_port") or 8080)
        except (TypeError, ValueError):
            port = 8080
        try:
            self._webhook_server = make_webhook_server(self, host, port)
            logger.info("вебхуки слушаются на %s:%s", host, port)
        except OSError as exc:
            logger.warning("не удалось поднять вебхук-сервер: %s", exc)

    def handle_webhook(self, path: str, headers: Any, body: bytes) -> tuple[int, str]:
        for provider in self.providers.values():
            if not provider.configured() or not provider.matches(path):
                continue
            try:
                event = provider.handle_webhook(path, headers, body)
            except WebhookRejected as exc:
                logger.warning("вебхук %s отклонён: %s", path, exc)
                return 401, '{"error":"unauthorized"}'
            if event is None:
                return 200, '{"status":"ignored"}'
            if event.status == "paid":
                self._accept_provider_payment(provider, event)
            elif event.status == "canceled":
                row = self.store.find_by_external(provider.name, event.external_id)
                if row:
                    self.store.set_status(int(row["id"]), "canceled")
                    self.store.log(int(row["id"]), "canceled", event.external_id)
            return 200, '{"status":"ok"}'
        return 404, '{"error":"not found"}'

    def _accept_provider_payment(self, provider: PaymentProvider, event: WebhookEvent) -> bool:
        row = self.store.find_by_external(provider.name, event.external_id)
        if row is None:
            logger.warning("вебхук %s: счёт не найден", event.external_id)
            return False
        if not self.store.mark_paid(int(row["id"])):
            return False
        self.store.log(int(row["id"]), "paid", event.external_id)
        charge_id = f"{provider.name}:{event.external_id}"
        if not self._mark_processed(charge_id) or charge_id in self._pending:
            return False
        self._queue_payment(
            charge_id,
            str(row["plan_id"]),
            str(row["device"]),
            int(row["chat_id"]),
            int(row["user_id"]),
        )
        self._fulfill_pending(force=True)
        return True

    def poll_provider_payments(self) -> int:
        """Резервный путь без публичного домена: спрашиваем статус у API сами."""
        accepted = 0
        for row in self.store.pending():
            provider = self.providers.get(str(row["provider"]))
            if provider is None or not provider.configured():
                continue
            status = provider.check_status(str(row["external_id"]))
            if status == "paid":
                event = WebhookEvent(
                    str(row["external_id"]), "paid", str(row["amount"]), str(row["currency"])
                )
                if self._accept_provider_payment(provider, event):
                    accepted += 1
            elif status == "canceled":
                self.store.set_status(int(row["id"]), "canceled")
                self.store.log(int(row["id"]), "canceled", str(row["external_id"]))
        return accepted

    def on_pay_method(
        self,
        chat_id: int,
        user_id: int,
        method: str,
        plan_id: str,
        device: str,
    ) -> None:
        self.refresh_plans()
        plan = self.plan(plan_id)
        if plan is None:
            self._send(chat_id, "Тариф не найден, откройте меню заново.", main_keyboard())
            return
        provider = self.providers.get(method)
        if provider is None or not provider.configured():
            self._send(
                chat_id,
                "Этот способ оплаты сейчас недоступен. Выберите другой:",
                payment_method_keyboard(plan_id, device),
            )
            return
        try:
            result = provider.create_payment(plan, device, chat_id, user_id)
        except Exception as exc:
            logger.warning("счёт %s не создан: %s", method, exc)
            self._send(
                chat_id,
                "Не удалось создать счёт. Попробуйте другой способ оплаты.",
                payment_method_keyboard(plan_id, device),
            )
            return
        if method == PAY_STARS:
            return  # счёт уже показан сообщением sendInvoice
        text = (
            f"🧾 Счёт на <b>{plan['title']}</b> ({device_title(device)}) создан.\n"
            f"Сумма: <b>{result.amount} {result.currency}</b>\n\n"
            "Оплатите и нажмите «Проверить оплату» — лицензия придёт сюда же."
        )
        self._send(
            chat_id,
            text,
            payment_link_keyboard(result.url) if result.url else check_keyboard(result.row_id),
        )

    def _check_payment(self, chat_id: int, data: str) -> None:
        row = None
        if data == "check:link":
            row = self.store.conn.execute(
                """SELECT * FROM payments
                   WHERE chat_id=? AND status='pending' AND provider!='stars'
                   ORDER BY id DESC LIMIT 1""",
                (chat_id,),
            ).fetchone()
        else:
            try:
                row_id = int(data.split(":", 1)[1])
            except (IndexError, ValueError):
                row_id = 0
            found = self.store.get(row_id)
            if found and int(found["chat_id"]) == chat_id:
                row = found
        if row is None:
            self._send(chat_id, "Счёт не найден. Оформите новый.", main_keyboard())
            return
        provider = self.providers.get(str(row["provider"]))
        if provider is None or not provider.configured():
            self._send(chat_id, "Проверка недоступна, попробуйте позже.", main_keyboard())
            return
        status = provider.check_status(str(row["external_id"]))
        if status == "paid":
            self._accept_provider_payment(
                provider,
                WebhookEvent(
                    str(row["external_id"]), "paid", str(row["amount"]), str(row["currency"])
                ),
            )
            self._send(chat_id, "Оплата подтверждена — лицензия уже отправлена.")
        elif status == "canceled":
            self.store.set_status(int(row["id"]), "canceled")
            self._send(chat_id, "Счёт отменён. Оформите новый.", main_keyboard())
        else:
            self._send(
                chat_id,
                "Платёж ещё не подтверждён эквайером. Проверьте ещё раз через минуту.",
                check_keyboard(int(row["id"])),
            )

    # ------------------------------------------------------------- admin gate

    def _is_admin(self, user_id: int) -> bool:
        if not user_id:
            return False
        if self.admin_telegram_id and user_id == self.admin_telegram_id:
            return True
        return self.store.is_admin(user_id)

    def _claim_admin(self, user_id: int) -> None:
        """Первый, кто открыл панель до настройки ADMIN_TELEGRAM_ID, стал админом."""
        if not user_id or self.admin_telegram_id or self._is_admin(user_id):
            return
        self.admin_telegram_id = user_id
        self.store.add_admin(user_id)
        logger.warning("админ назначен первым /admin: %s", user_id)

    def _admin_stats(self, chat_id: int) -> None:
        stats = self.store.stats()
        counts = stats["counts"]
        providers = stats["providers"]
        revenue = stats["revenue"]
        active = sum(1 for entry in self._licenses.values() if int(entry.get("days_left") or 0) > 0)
        lines = [
            "📊 <b>Сводка ShieldVPN</b>",
            f"Аккаунтов с лицензией: {len(self._licenses)}",
            f"Активных подписок: {active}",
            f"Оплачено счетов: {counts.get('paid', 0)}",
            f"Ожидают подтверждения: {counts.get('pending', 0)}",
            f"В очереди выдачи: {len(self._pending)}",
            "Каналы оплаты:",
        ]
        for name in (PAY_STARS, PAY_SBP, PAY_CRYPTO, PAY_WATA):
            count = int(providers.get(name, 0))
            if count:
                lines.append(f"• {PAYMENT_TITLES[name]}: {count}")
        if revenue:
            lines.append("Суммы счетов:")
            for name, amount in revenue.items():
                lines.append(f"• {PAYMENT_TITLES.get(name, name)}: {amount:.2f}")
        lines.append(
            "Провайдеры: "
            + ", ".join(
                f"{PAYMENT_TITLES[name]}={'on' if self.providers[name].configured() else 'off'}"
                for name in (PAY_STARS, PAY_SBP, PAY_CRYPTO, PAY_WATA)
            )
        )
        self._send(chat_id, "\n".join(lines), admin_keyboard())

    def _admin_payments(self, chat_id: int) -> None:
        rows = self.store.recent(10)
        if not rows:
            text = "Платежей пока нет."
        else:
            lines = ["🧾 <b>Последние платежи</b>"]
            for row in rows:
                lines.append(
                    f"#{row['id']} {PAYMENT_TITLES.get(row['provider'], row['provider'])} "
                    f"{row['plan_id']}/{row['device']} — {row['amount']} {row['currency']} "
                    f"[{row['status']}]"
                )
            text = "\n".join(lines)
        self._send(chat_id, text, admin_keyboard())

    def _broadcast(self, chat_id: int, text: str) -> None:
        targets = {int(row["chat_id"]) for row in self.store.recent(500)}
        targets.update(int(key) for key in self._licenses)
        sent = 0
        for target in targets:
            if target <= 0:
                continue
            try:
                self._send(target, text)
                sent += 1
                time.sleep(0.05)
            except TelegramError as exc:
                logger.warning("рассылка %s не доставлена: %s", target, exc)
        self._send(chat_id, f"Рассылка отправлена: {sent} из {len(targets)}.")

    def _send_platform(self, chat_id: int, user_id: int, client: str) -> None:
        stored = self._licenses.get(str(user_id)) or {}
        token = str(stored.get("token") or "")
        if client == "apk":
            if not self.apk_path:
                self._send(chat_id, "APK временно недоступен, попробуйте позже.", client_keyboard())
                return
            caption = "🤖 <b>ShieldVPN для Android</b> — установочный APK во вложении."
            if token:
                caption += (
                    "\n\nПосле установки вставьте ссылку активации:\n"
                    f"<code>{activation_url(self.public_base_url, token)}</code>"
                )
            self.api_document(chat_id, self.apk_path, caption, client_keyboard())
            return
        if not token:
            self._send(chat_id, "Откройте «Моя подписка», чтобы получить ссылку.", client_keyboard())
            return
        self._send(
            chat_id,
            platform_text(client, token, self.public_base_url, self.incy_url),
            client_keyboard(),
        )

    # ------------------------------------------------------------------ router

    def handle_update(self, update: dict[str, Any]) -> None:
        if "pre_checkout_query" in update:
            self.on_pre_checkout(update["pre_checkout_query"])
            return
        if "callback_query" in update:
            self.on_callback(update["callback_query"])
            return
        message = update.get("message") or {}
        if not message:
            return
        if message.get("successful_payment"):
            self.on_successful_payment(message)
            return
        self.on_message(message)

    # ------------------------------------------------------------------ texts

    def _send(
        self,
        chat_id: int,
        text: str,
        keyboard: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if keyboard:
            payload["reply_markup"] = keyboard
        self.api("sendMessage", payload)

    def _menu_text(self) -> str:
        return start_text(self.plans, self.trial_days)

    # --------------------------------------------------------------- messages

    def on_message(self, message: dict[str, Any]) -> None:
        chat_id = int((message.get("chat") or {}).get("id") or 0)
        if not chat_id:
            return
        text = str(message.get("text") or "").strip()
        lowered = text.lower()
        user_id = int((message.get("from") or {}).get("id") or 0)

        if user_id in self._awaiting_broadcast and not lowered.startswith("/"):
            self._awaiting_broadcast.discard(user_id)
            if self._is_admin(user_id):
                self._broadcast(chat_id, text)
            return

        if lowered.startswith("/start") or lowered.startswith("/menu"):
            self._send(chat_id, self._menu_text(), main_keyboard())
            return
        if lowered.startswith("/help"):
            self._send(chat_id, "Выберите устройство:", device_keyboard("help"))
            return
        if lowered.startswith("/admin"):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_admin(chat_id, user_id, text)
            return
        if lowered.startswith("/buy") or lowered.startswith("/subscribe"):
            self._send(chat_id, "Выберите устройство:", device_keyboard("buy"))
            return
        if lowered.startswith("/mine") or lowered.startswith("/my"):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_my_subscription(chat_id, user_id)
            return
        if LICENSE_RE.search(text):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_license_text(chat_id, text, user_id)
            return

        self._send(
            chat_id,
            "Я помогу оформить подписку ShieldVPN.\n\n"
            "• /start — меню и тарифы\n"
            "• /buy — купить подписку\n"
            "• /mine — моя подписка\n"
            "• /help — как подключиться\n\n"
            "Если у вас уже есть ссылка активации, просто отправьте её сообщением.",
            main_keyboard(),
        )

    def on_license_text(self, chat_id: int, text: str, user_id: int = 0) -> None:
        match = LICENSE_RE.search(text or "")
        if not match:
            self._send(chat_id, "Не нашёл код в сообщении. Пришлите ссылку целиком.")
            return
        token = match.group(0)
        try:
            info = self.worker.license_info(token)
        except WorkerError as exc:
            if exc.status == 403:
                self._send(chat_id, "Эта лицензия недействительна или истекла.")
            else:
                self._send(chat_id, "Сервис подписок недоступен, попробуйте позже.")
            logger.info("license lookup failed: %s", exc)
            return
        device = str(info.get("device") or DEVICE_ANDROID)
        if device not in (DEVICE_ANDROID, DEVICE_IOS):
            device = DEVICE_ANDROID
        self._send_license(chat_id, token, info, device, user_id)

    # --------------------------------------------------------------- account

    def on_my_subscription(self, chat_id: int, user_id: int) -> None:
        stored = self._licenses.get(str(user_id))
        if not stored:
            self._send(chat_id, no_subscription_text(), client_keyboard())
            return
        info = {
            "expires_on": stored.get("expires_on") or "",
            "days_left": int(stored.get("days_left") or 0),
        }
        device = str(stored.get("device") or DEVICE_ANDROID)
        if device not in (DEVICE_ANDROID, DEVICE_IOS):
            device = DEVICE_ANDROID
        # Перепроверяем у воркера: подписка могла истечь или быть отозвана.
        try:
            live = self.worker.license_info(str(stored.get("token") or ""))
        except WorkerError as exc:
            if exc.status == 403:
                self._send(
                    chat_id,
                    "Подписка больше не активна. Оформите новую — это займёт минуту.",
                    main_keyboard(),
                )
                self._licenses.pop(str(user_id), None)
                return
            logger.info("не удалось перепроверить подписку: %s", exc)
        else:
            info = {
                "expires_on": str(live.get("expires_on") or info["expires_on"]),
                "days_left": int(live.get("days_left") or info["days_left"]),
            }
            device = str(live.get("device") or device)
        self._send_license(
            chat_id,
            str(stored.get("token") or ""),
            info,
            device,
            user_id,
        )

    # --------------------------------------------------------------- admin

    def on_admin(self, chat_id: int, user_id: int, text: str) -> None:
        self._claim_admin(user_id)
        if not self._is_admin(user_id):
            self._send(chat_id, "Команда доступна только администратору.")
            return
        parts = text.split()
        if len(parts) == 1 or parts[1].lower() == "help":
            self._send(chat_id, admin_help_text(self.plans), admin_keyboard())
            return
        command = parts[1].lower()
        if command == "ping":
            try:
                self.worker.plans()
                status = "воркер отвечает"
            except WorkerError as exc:
                status = f"воркер не отвечает: {exc}"
            self._send(chat_id, f"🟢 Бот работает, {status}.", admin_keyboard())
            return
        if command == "whoami":
            self._send(chat_id, f"Ваш Telegram ID: <code>{user_id}</code>", admin_keyboard())
            return
        if command == "stats":
            self._admin_stats(chat_id)
            return
        if command == "payments":
            self._admin_payments(chat_id)
            return
        if command == "broadcast":
            message = text.split(None, 2)
            if len(message) < 3:
                self._awaiting_broadcast.add(user_id)
                self._send(chat_id, "Пришлите следующим сообщением текст рассылки.")
            else:
                self._broadcast(chat_id, message[2])
            return
        if command not in ("issue", "issue_license") or len(parts) < 4:
            self._send(chat_id, admin_help_text(self.plans), admin_keyboard())
            return
        plan_id, device = parts[2], parts[3].lower()
        target = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else user_id
        if device not in (DEVICE_ANDROID, DEVICE_IOS):
            self._send(chat_id, "Устройство: android или ios.")
            return
        self.refresh_plans()
        if self.plan(plan_id) is None:
            self._send(chat_id, admin_help_text(self.plans))
            return
        try:
            info = self.worker.issue(plan_id, device)
        except WorkerError as exc:
            self._send(chat_id, f"Воркер отказал: {exc}")
            return
        token = _token_from(info)
        if not token:
            self._send(chat_id, "Воркер вернул ответ без лицензии.")
            return
        self._send_license(target, token, info, device, target)
        if target != chat_id:
            self._send(
                chat_id,
                f"Готово: <code>{plan_id}</code> / {device_title(device)} → "
                f"<code>{target}</code>.\n"
                f"{activation_url(self.public_base_url, token)}",
            )
        logger.info("админ выдал лицензию: %s/%s для %s", plan_id, device, target)

    # -------------------------------------------------------------- callbacks

    def on_callback(self, callback: dict[str, Any]) -> None:
        callback_id = str(callback.get("id") or "")
        message = callback.get("message") or {}
        chat_id = int((message.get("chat") or {}).get("id") or 0)
        user_id = int((callback.get("from") or {}).get("id") or 0)
        data = str(callback.get("data") or "")

        if callback_id:
            # Кнопка может быть нажата, пока бот был недоступен: Telegram
            # отклоняет старый query_id. Саму команду всё равно выполняем.
            try:
                self.api("answerCallbackQuery", {"callback_query_id": callback_id})
            except TelegramError as exc:
                logger.warning("не удалось подтвердить кнопку: %s", exc)
        if not chat_id:
            return

        if data == "menu":
            self._replace(chat_id, message, self._menu_text(), main_keyboard())
            return
        if data == "mine":
            self.on_my_subscription(chat_id, user_id)
            return

        if data.startswith("admin:"):
            self._claim_admin(user_id)
            if not self._is_admin(user_id):
                self._send(chat_id, "Команда доступна только администратору.")
                return
            action = data.split(":", 1)[1]
            if action == "stats":
                self._admin_stats(chat_id)
            elif action == "payments":
                self._admin_payments(chat_id)
            elif action == "broadcast":
                self._awaiting_broadcast.add(user_id)
                self._send(chat_id, "Пришлите следующим сообщением текст рассылки.")
            elif action == "ping":
                try:
                    self.worker.plans()
                    status = "воркер отвечает"
                except WorkerError as exc:
                    status = f"воркер не отвечает: {exc}"
                self._send(chat_id, f"🟢 Бот работает, {status}.", admin_keyboard())
            else:
                self._send(chat_id, admin_help_text(self.plans), admin_keyboard())
            return

        pay_pick = parse_pay_callback(data)
        if pay_pick is not None:
            self.on_pay_method(chat_id, user_id, *pay_pick)
            return

        if data.startswith("check:"):
            self._check_payment(chat_id, data)
            return

        if data.startswith("platform:"):
            self._send_platform(chat_id, user_id, data.split(":", 1)[1])
            return

        if data == "help:incy":
            self._send(chat_id, incy_caveat() + f"\n\nКлиент: {self.incy_url}", main_keyboard())
            return

        plan_pick = parse_plan_callback(data)
        if plan_pick is not None:
            self.on_plan(chat_id, *plan_pick)
            return

        parsed = parse_callback(data)
        if parsed is None:
            self._send(chat_id, "Кнопка устарела, откройте меню заново.", main_keyboard())
            return
        action, value = parsed

        if action == "trial" and value == "pick":
            self._send(
                chat_id,
                f"Пробный период на {self.trial_days} дня.\n"
                "Выберите устройство:",
                device_keyboard("trial"),
            )
            return
        if action == "trial" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self.on_trial(chat_id, user_id, value)
            return
        if action == "buy" and value == "pick":
            self._send(chat_id, "Выберите устройство:", device_keyboard("buy"))
            return
        if action == "buy" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self.refresh_plans()
            self._send(
                chat_id,
                f"<b>{device_title(value)}</b>\n\nВыберите тариф. "
                "СБП, криптовалюта или звёзды Telegram — на ваш выбор.",
                plans_keyboard(value, self.plans),
            )
            return
        if action == "help" and value == "pick":
            self._send(chat_id, "Выберите устройство:", device_keyboard("help"))
            return
        if action == "help" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self._send(
                chat_id,
                help_text(value, self.happ_url, self.incy_url),
                client_keyboard() if value == DEVICE_ANDROID else main_keyboard(),
            )
            return

        self._send(chat_id, self._menu_text(), main_keyboard())

    def _replace(
        self,
        chat_id: int,
        message: dict[str, Any],
        text: str,
        keyboard: dict[str, Any],
    ) -> None:
        message_id = int(message.get("message_id") or 0)
        if not message_id:
            self._send(chat_id, text, keyboard)
            return
        try:
            self.api(
                "editMessageText",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                    "reply_markup": keyboard,
                },
            )
        except TelegramError:
            self._send(chat_id, text, keyboard)

    # ------------------------------------------------------------------ trial

    def on_trial(self, chat_id: int, user_id: int, device: str) -> None:
        if not user_id:
            self._send(chat_id, "Не удалось определить аккаунт, попробуйте ещё раз.")
            return
        device_id = f"tg-{user_id}-{device}"
        try:
            info = _retry_worker(lambda: self.worker.trial(device, device_id))
        except WorkerError as exc:
            if exc.status == 409:
                self._send(
                    chat_id,
                    "Пробный период уже использован на этом аккаунте.\n\n"
                    "Подписка стоит от 149 ₽ в месяц.",
                    trial_used_keyboard(),
                )
            else:
                self._send(
                    chat_id, "Не получилось выдать пробный период. Попробуйте позже."
                )
            logger.info("trial отказан: %s", exc)
            return

        token = _token_from(info)
        if not token:
            self._send(chat_id, "Сервис вернул некорректный ответ, попробуйте позже.")
            logger.error("trial без лицензии в ответе: %s", info)
            return
        self._send_license(chat_id, token, info, device, user_id)

    # ------------------------------------------------------------------- plan

    def on_plan(self, chat_id: int, plan_id: str, device: str) -> None:
        self.refresh_plans()
        plan = self.plan(plan_id)
        if plan is None:
            self._send(chat_id, "Тариф не найден, откройте меню заново.", main_keyboard())
            return
        self._send(
            chat_id,
            f"<b>{plan['title']}</b> — {plan['price_rub']} ₽\n\n"
            "Выберите способ оплаты:",
            payment_method_keyboard(plan_id, device),
        )

    # --------------------------------------------------------------- payments

    def on_pre_checkout(self, query: dict[str, Any]) -> None:
        query_id = str(query.get("id") or "")
        payload = parse_payment_payload(str(query.get("invoice_payload") or ""))
        ok = payload is not None and self.plan(payload[0]) is not None
        body: dict[str, Any] = {"pre_checkout_query_id": query_id, "ok": ok}
        if not ok:
            body["error_message"] = "Тариф устарел, откройте меню заново."
        self.api("answerPreCheckoutQuery", body)

    def on_successful_payment(self, message: dict[str, Any]) -> None:
        chat_id = int((message.get("chat") or {}).get("id") or 0)
        payment = message.get("successful_payment") or {}
        charge_id = str(payment.get("telegram_payment_charge_id") or "")
        payload = parse_payment_payload(str(payment.get("invoice_payload") or ""))
        if not payload or not chat_id:
            logger.warning("платёж без валидного payload: %s", charge_id)
            return
        if not self._mark_processed(charge_id):
            logger.info("платёж %s уже обработан", charge_id)
            return

        plan_id, device, buyer_id = payload
        row = self.store.find_pending_stars(chat_id, plan_id)
        plan = self.plan(plan_id)
        expected = int((plan or {}).get("price_stars") or 0)
        actual = int(payment.get("total_amount") or 0)
        if row is not None and expected and actual != expected:
            logger.warning(
                "Stars-платёж %s: сумма %s не совпала с тарифом %s",
                charge_id,
                actual,
                expected,
            )
            return
        if row is not None:
            self.store.set_external(int(row["id"]), charge_id)
            self.store.mark_paid(int(row["id"]), charge_id)
            self.store.log(int(row["id"]), "paid", charge_id)
        if charge_id in self._pending:
            return
        self._queue_payment(charge_id, plan_id, device, chat_id, buyer_id)
        self._fulfill_pending(force=True)
        logger.info(
            "оплата: plan=%s device=%s stars=%s",
            plan_id,
            device,
            str(payment.get("total_amount") or ""),
        )

    # ----------------------------------------------------------------- output

    def _send_license(
        self,
        chat_id: int,
        token: str,
        info: dict[str, Any],
        device: str,
        user_id: int = 0,
    ) -> None:
        self._remember_license(user_id, info, device)
        text = license_text(
            device=device,
            token=token,
            base_url=self.public_base_url,
            expires_on=str(info.get("expires_on") or ""),
            days_left=int(info.get("days_left") or 0),
            happ_url=self.happ_url,
            incy_url=self.incy_url,
        )
        keyboard = license_keyboard(device) if device == DEVICE_ANDROID else main_keyboard()
        self._send(chat_id, text, keyboard)


def _token_from(info: dict[str, Any]) -> str:
    """Лицензия из ответа воркера: поле `token` или параметр в ссылке."""
    direct = str(info.get("token") or "").strip()
    if LICENSE_RE.fullmatch(direct):
        return direct
    for key in ("subscription_url", "ios_url"):
        value = urllib.parse.unquote(str(info.get(key) or ""))
        match = LICENSE_RE.search(value)
        if match:
            return match.group(0)
    return ""


def build_bot_from_env() -> BillingBot:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN не задан")
    admin_token = os.getenv("ADMIN_TOKEN", "").strip()
    # ADMIN_TOKEN нужен только ручной админке. Без него бот подтверждает себя
    # воркеру собственным BOT_TOKEN — его подставляет платформа хостинга.
    base_url = os.getenv("PUBLIC_BASE_URL", "https://vpn-auth.de1.netrun.io").strip()
    # Bothost монтирует постоянный диск в DATA_DIR (/app/data): файлы рядом с
    # кодом переживают перезапуск, но не пересборку контейнера.
    data_dir = Path(os.getenv("DATA_DIR") or (Path(__file__).resolve().parent / "data"))
    webhook_config: dict[str, Any] = {
        "webhook_enabled": os.getenv("WEBHOOK_ENABLED", "").lower() in ("1", "true", "yes"),
        "webhook_host": os.getenv("WEBHOOK_HOST", "0.0.0.0"),
        "webhook_port": _env_int("WEBHOOK_PORT", 8080),
        "yookassa_shop_id": os.getenv("YOOKASSA_SHOP_ID", ""),
        "yookassa_secret": os.getenv("YOOKASSA_SECRET_KEY", ""),
        "yookassa_ip_check": os.getenv("YOOKASSA_IP_CHECK", ""),
        "return_url": os.getenv("YOOKASSA_RETURN_URL", "https://t.me/taskovpnbot"),
        "cryptobot_token": os.getenv("CRYPTOBOT_TOKEN", ""),
        "crypto_asset": os.getenv("CRYPTO_ASSET", "USDT"),
        "usdt_rub_rate": _env_int("USDT_RUB_RATE", 95),
        "ton_rub_rate": _env_int("TON_RUB_RATE", 350),
        "wata_token": os.getenv("WATA_TOKEN", ""),
        "wata_api_url": os.getenv("WATA_API_URL", "https://api.wata.pro/api/h2h"),
        "wata_public_key": os.getenv("WATA_PUBLIC_KEY", ""),
        "wata_currency": os.getenv("WATA_CURRENCY", "RUB"),
        "wata_success_url": os.getenv("WATA_SUCCESS_URL", ""),
        "wata_fail_url": os.getenv("WATA_FAIL_URL", ""),
        "wata_terminal_id": os.getenv("WATA_TERMINAL_ID", ""),
        "wata_webhook_path": os.getenv("WATA_WEBHOOK_PATH", "/webhook/wata"),
    }
    return BillingBot(
        token=token,
        worker=WorkerClient(base_url, admin_token=admin_token, bot_token=token),
        public_base_url=base_url,
        apk_path=_apk_path_from_env(),
        happ_url=os.getenv("HAPP_ANDROID_URL", "https://happ.su"),
        incy_url=os.getenv("INCY_URL", "https://happ.su"),
        support_url=os.getenv("SUPPORT_URL", ""),
        processed_path=Path(
            os.getenv("PAYMENTS_FILE", str(data_dir / "payments.json"))
        ),
        admin_telegram_id=int(os.getenv("ADMIN_TELEGRAM_ID", "0") or 0),
        licenses_path=Path(
            os.getenv("LICENSES_FILE", str(data_dir / "licenses.json"))
        ),
        pending_path=Path(
            os.getenv("PENDING_FILE", str(data_dir / "pending.json"))
        ),
        payments_db_path=Path(
            os.getenv("PAYMENTS_DB", str(data_dir / "payments.sqlite3"))
        ),
        webhook_config=webhook_config,
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    build_bot_from_env().run()
