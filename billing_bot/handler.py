# -*- coding: utf-8 -*-
"""Telegram-бот продаж ShieldVPN.

Работает на длинном опросе `getUpdates`: отдельный сервер, вебхук и домен не
нужны, а на Netrun/Railway хватает одного процесса. Оплата — Telegram Stars
(currency ``XTR``): в РФ это единственный платёжный путь, который не требует
юрлица, эквайринга и проверки магазина приложений.

Поток:
    /start → «Пробный период» или «Купить» → Android / iPhone → тариф →
    счёт в Stars → `successful_payment` → лицензия из воркера → сообщение со
    ссылкой активации.

Тарифы и лицензии выдаёт воркер: у бота нет ни `LICENSE_SECRET`, ни своей базы.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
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
        parse_callback,
        parse_payment_payload,
        parse_plan_callback,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        start_text,
        trial_used_keyboard,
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
        parse_callback,
        parse_payment_payload,
        parse_plan_callback,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        start_text,
        trial_used_keyboard,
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
        apk_url: str,
        happ_url: str,
        incy_url: str,
        support_url: str = "",
        processed_path: Path | None = None,
        admin_telegram_id: int = 0,
        licenses_path: Path | None = None,
        pending_path: Path | None = None,
    ) -> None:
        self.token = token
        self.worker = worker
        self.public_base_url = public_base_url.rstrip("/")
        self.apk_url = apk_url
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
            self._send(chat_id, no_subscription_text(), main_keyboard())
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
        if not self.admin_telegram_id or user_id != self.admin_telegram_id:
            self._send(chat_id, "Команда доступна только администратору.")
            return
        parts = text.split()
        if len(parts) == 1 or parts[1].lower() == "help":
            self._send(chat_id, admin_help_text(self.plans))
            return
        if parts[1].lower() == "ping":
            self._send(chat_id, "🟢 Бот работает, воркер отвечает.")
            return
        if parts[1].lower() not in ("issue", "issue_license"):
            self._send(chat_id, admin_help_text(self.plans))
            return
        if len(parts) < 4:
            self._send(chat_id, admin_help_text(self.plans))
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
                f"Пробный период на {self.trial_days} дня — бесплатно.\n"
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
                "Оплата — звёздами Telegram, карта не нужна.",
                plans_keyboard(value, self.plans),
            )
            return
        if action == "help" and value == "pick":
            self._send(chat_id, "Выберите устройство:", device_keyboard("help"))
            return
        if action == "help" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self._send(
                chat_id,
                help_text(value, self.apk_url, self.happ_url, self.incy_url),
                main_keyboard(),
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
        stars = int(plan.get("price_stars") or 1)
        self.api(
            "sendInvoice",
            {
                "chat_id": chat_id,
                "title": f"ShieldVPN — {plan['title']}",
                "description": (
                    f"Доступ на {plan['days']} дней для {device_title(device)}. "
                    "Обход DPI для YouTube и автовыбор серверов."
                ),
                "payload": payment_payload(plan_id, device, chat_id),
                "currency": "XTR",
                "prices": [{"label": str(plan["title"]), "amount": stars}],
                "reply_markup": {
                    "inline_keyboard": [[{"text": "← Назад", "callback_data": "buy:pick"}]]
                },
            },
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
            apk_url=self.apk_url,
            happ_url=self.happ_url,
            incy_url=self.incy_url,
        )
        self._send(chat_id, text, main_keyboard())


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
    return BillingBot(
        token=token,
        worker=WorkerClient(base_url, admin_token=admin_token, bot_token=token),
        public_base_url=base_url,
        apk_url=os.getenv(
            "APK_URL",
            "https://github.com/murshahsinov-bit/vpn-constructor/releases/latest",
        ),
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
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    build_bot_from_env().run()
