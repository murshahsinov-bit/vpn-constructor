# -*- coding: utf-8 -*-
"""Telegram-бот продаж TASKO VPN.

Работает на длинном опросе `getUpdates`. Оплата — Telegram Stars (``XTR``),
СБП через YooKassa, карты через Platega и USDT/TON через Crypto Pay; статус
счетов проверяется через API провайдеров, а вебхуки (при наличии домена)
только ускоряют выдачу.

Поток:
    /start → «Пробный период» или «Купить» → Android / iPhone → тариф →
    выбор способа оплаты → подтверждение → лицензия воркера → ссылка активации.

Тарифы и лицензии выдаёт воркер: у бота нет ни `LICENSE_SECRET`, ни своей базы.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import sqlite3
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
import sys

for _root in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if (_root / "shared" / "constants.py").is_file() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
from shared.constants import fallback_plans
from shared.site_auth import make_site_auth

try:  # запуск как пакет: python -m billing_bot.handler
    from .core import (
        DEVICE_ANDROID,
        activation_url,
        admin_help_text,
        expired_text,
        expiry_text,
        faq_keyboard,
        faq_text,
        no_subscription_text,
        renewal_keyboard,
        DEVICE_IOS,
        device_keyboard,
        device_title,
        download_keyboard,
        downloads_text,
        help_text,
        license_text,
        legal_keyboard,
        main_keyboard,
        admin_keyboard,
        check_keyboard,
        client_keyboard,
        incy_caveat,
        license_keyboard,
        normalize_plmn,
        operator_keyboard,
        parse_callback,
        parse_pay_callback,
        payment_link_keyboard,
        payment_method_keyboard,
        platform_text,
        PAY_CRYPTO,
        PAY_SBP,
        PAY_STARS,
        PAY_PLATEGA_CARD,
        PAY_PLATEGA_SBP,
        PAYMENT_TITLES,
        PROMO_MAX_DAYS,
        REFERRAL_BONUS_DAYS,
        admin_issue_keyboard,
        PROMO_MAX_PERCENT,
        PROMO_RE,
        apply_promo_to_plan,
        cabinet_keyboard,
        cabinet_text,
        history_keyboard,
        parse_payment_payload,
        parse_payment_payload_ex,
        parse_payment_payload_with_invoice,
        parse_plan_callback,
        parse_start_referral,
        payment_history_text,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        promo_keyboard,
        promo_text,
        referral_keyboard,
        referral_link,
        referral_text,
        start_text,
        subscribe_keyboard,
        subscribe_text,
        subscription_status_text,
        trial_used_keyboard,
    )
    from .payments import (
        CryptoProvider,
        FileIdCache,
        GistBackup,
        PaymentProvider,
        PaymentStore,
        PlategaProvider,
        PlategaSbpProvider,
        SBPProvider,
        StarsProvider,
        WebhookEvent,
        WebhookRejected,
        FILE_ID_CACHE_NAME,
        BACKUP_ENC_EXT,
        archive_sha256,
        create_data_archive,
        data_dir_has_state,
        decrypt_archive,
        encrypt_archive,
        extract_data_archive,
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
        faq_keyboard,
        faq_text,
        no_subscription_text,
        renewal_keyboard,
        DEVICE_IOS,
        device_keyboard,
        device_title,
        download_keyboard,
        downloads_text,
        help_text,
        license_text,
        legal_keyboard,
        main_keyboard,
        admin_keyboard,
        check_keyboard,
        client_keyboard,
        incy_caveat,
        license_keyboard,
        normalize_plmn,
        operator_keyboard,
        parse_callback,
        parse_pay_callback,
        payment_link_keyboard,
        payment_method_keyboard,
        platform_text,
        PAY_CRYPTO,
        PAY_SBP,
        PAY_STARS,
        PAY_PLATEGA_CARD,
        PAY_PLATEGA_SBP,
        PAYMENT_TITLES,
        PROMO_MAX_DAYS,
        REFERRAL_BONUS_DAYS,
        admin_issue_keyboard,
        PROMO_MAX_PERCENT,
        PROMO_RE,
        apply_promo_to_plan,
        cabinet_keyboard,
        cabinet_text,
        history_keyboard,
        parse_payment_payload,
        parse_payment_payload_ex,
        parse_payment_payload_with_invoice,
        parse_plan_callback,
        parse_start_referral,
        payment_history_text,
        payment_payload,
        plan_by_id,
        plans_keyboard,
        promo_keyboard,
        promo_text,
        referral_keyboard,
        referral_link,
        referral_text,
        start_text,
        subscribe_keyboard,
        subscribe_text,
        subscription_status_text,
        trial_used_keyboard,
    )
    from payments import (  # type: ignore[no-redef]
        CryptoProvider,
        FileIdCache,
        GistBackup,
        PaymentProvider,
        PaymentStore,
        PlategaProvider,
        PlategaSbpProvider,
        SBPProvider,
        StarsProvider,
        WebhookEvent,
        WebhookRejected,
        FILE_ID_CACHE_NAME,
        BACKUP_ENC_EXT,
        archive_sha256,
        create_data_archive,
        data_dir_has_state,
        decrypt_archive,
        encrypt_archive,
        extract_data_archive,
        make_webhook_server,
    )
    from worker_client import WorkerClient, WorkerError  # type: ignore[no-redef]

try:
    from .logging_safety import safe_exception, safe_text, safe_webhook_path
    from .validators import bounded_int, promo_code, safe_html
except ImportError:  # запуск как скрипт
    from logging_safety import safe_exception, safe_text, safe_webhook_path  # type: ignore[no-redef]
    from validators import bounded_int, promo_code, safe_html  # type: ignore[no-redef]

try:
    from .legal_texts import (
        DOCUMENT_TITLES,
        LEGAL_DOCS,
        REVIEW_MARKER,
        SUPPORT_CONTACT,
        SUPPORT_URL,
    )
except ImportError:  # запуск как скрипт
    from legal_texts import (  # type: ignore[no-redef]
        DOCUMENT_TITLES,
        LEGAL_DOCS,
        REVIEW_MARKER,
        SUPPORT_CONTACT,
        SUPPORT_URL,
    )

logger = logging.getLogger("shieldvpn.billing_bot")

TELEGRAM_API = "https://api.telegram.org"
LICENSE_RE = re.compile(r"SVS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")

#: Резервные адреса того же воркера на случай сетевого сбоя основного домена.
WORKER_FALLBACK_URLS = (
    "https://taskovpn.duckdns.org",
    "https://taskovpn.212-193-3-178.nip.io",
    "https://tasko.212-193-3-178.nip.io",
    "https://taskovpn.212.193.3.178.sslip.io",
)
# Strict client matrix: no desktop/v2rayN/Happ links.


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
    return Path(__file__).resolve().parent.parent / "assets" / "TaskoVPN.apk"


#: Изображения для визуальных экранов бота; путь можно переопределить
#: переменной PHOTO_<KEY> (например PHOTO_WELCOME=/app/assets/bot/welcome.png).
PHOTO_KEYS: tuple[str, ...] = (
    "welcome", "plans", "android", "iphone", "subscription", "support", "payment",
)
PHOTO_CAPTIONS: dict[str, str] = {
    "welcome": "TASKO VPN",
    "plans": "Выберите тариф",
    "android": "Android",
    "iphone": "iPhone / iPad",
    "subscription": "Моя подписка",
    "support": "Поддержка",
    "payment": "Оплата",
}
#: Telegram считает длину caption после разбора сущностей; с запасом держим
#: короткий caption, а полный текст всегда уходит отдельным sendMessage.
PHOTO_CAPTION_LIMIT = 900


def _photo_path_from_env(name: str) -> Path:
    configured = os.getenv(f"PHOTO_{name.upper()}", "").strip()
    if configured:
        return Path(configured).expanduser()
    # Воркер Netrun держит `billing_bot/` под корнем приложения, Bothost —
    # распаковывает файлы пакета прямо в корень. Поддерживаем оба layouts.
    here = Path(__file__).resolve().parent
    for assets in (here.parent / "assets", here / "assets"):
        candidate = assets / "bot" / f"{name}.png"
        if candidate.is_file():
            return candidate
    return here.parent / "assets" / "bot" / f"{name}.png"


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
            logger.warning(
                "воркер недоступен (попытка %s/%s): %s", attempt, attempts, safe_text(exc)
            )
            time.sleep(delay)
            delay = min(delay * 2, 10)
    raise RuntimeError("unreachable")

#: Тарифы, если воркер ещё не ответил (сразу после старта).
#: Цены в Stars считаются из общего списка, а не хардкодятся здесь.
FALLBACK_PLANS: tuple[dict[str, Any], ...] = fallback_plans()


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
        download_links: dict[str, str] | None = None,
        processed_path: Path | None = None,
        admin_telegram_id: int = 0,
        licenses_path: Path | None = None,
        pending_path: Path | None = None,
        payments_db_path: Path | str | None = None,
        webhook_config: dict[str, Any] | None = None,
        required_channel_id: str = "",
        data_dir: Path | str | None = None,
        backup_chat_id: int = 0,
        backup_gist_id: str = "",
        backup_gist_token: str = "",
        backup_interval_hours: float = 0.5,
    ) -> None:
        self.token = token
        self.worker = worker
        self.public_base_url = public_base_url.rstrip("/")
        self.apk_path = Path(apk_path) if apk_path else None
        self.photos: dict[str, Path] = {
            name: _photo_path_from_env(name) for name in PHOTO_KEYS
        }
        self.happ_url = ""  # legacy, strict matrix
        self.incy_url = incy_url
        self.support_url = support_url
        self.download_links = dict(download_links or {})
        self.required_channel_id = str(required_channel_id or "").strip()
        self.data_dir = Path(data_dir) if data_dir else None
        self.backup_chat_id = int(backup_chat_id or 0)
        self._file_ids = FileIdCache(
            self.data_dir / FILE_ID_CACHE_NAME if self.data_dir is not None else None
        )
        self._gist = GistBackup(backup_gist_id, backup_gist_token)
        self._backup_interval = max(0.25, float(backup_interval_hours or 0.5)) * 3600
        self._last_auto_backup_at = 0.0
        self._restored_data = False
        self._empty_data_dir = (
            self.data_dir is not None and not data_dir_has_state(self.data_dir)
        )
        if self._empty_data_dir:
            self._restored_data = self._restore_data_dir_if_needed()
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

        db_path = payments_db_path or ":memory:"
        self._payments_db_path = (
            Path(db_path) if str(db_path) != ":memory:" and db_path else None
        )
        self.store = PaymentStore(db_path)
        if self._empty_data_dir and not self._restored_data:
            # Заметка без секретов: оператор увидит её в админке/бэкапе.
            self.store.set_setting(
                "restore_note",
                "DATA_DIR был пуст: Gist не настроен, восстановите бэкап вручную.",
            )
        self._webhook_config = dict(webhook_config or {})
        self._webhook_server = None
        self._awaiting_broadcast: set[int] = set()
        self._user_busy: set[int] = set()
        self._awaiting_revoke: set[int] = set()
        self._awaiting_promo: set[int] = set()
        # Мастер выдачи: user_id → {"plan": …, "device": …} на втором шаге.
        self._awaiting_issue: dict[int, dict[str, str]] = {}
        self._bot_username = ""
        saved_admins = self.store.admins()
        if not self.admin_telegram_id and saved_admins:
            self.admin_telegram_id = saved_admins[0]
        self.providers: dict[str, PaymentProvider] = {
            PAY_STARS: StarsProvider(
                self.store, self._webhook_config, lambda payload: self.api("sendInvoice", payload)
            ),
            PAY_SBP: SBPProvider(self.store, self._webhook_config),
            PAY_CRYPTO: CryptoProvider(self.store, self._webhook_config),
            PAY_PLATEGA_CARD: PlategaProvider(self.store, self._webhook_config),
            PAY_PLATEGA_SBP: PlategaSbpProvider(self.store, self._webhook_config),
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
        except Exception as exc:  # сеть: в исключении может быть URL с токеном
            raise TelegramError(f"{method}: {safe_exception(exc)}") from exc
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body.get("result")

    def _upload(
        self,
        method: str,
        field: str,
        filename: str,
        content_type: str,
        content: bytes,
        chat_id: int,
        caption: str,
        keyboard: dict[str, Any] | None = None,
        timeout: int = 30,
    ) -> Any:
        """Отправить multipart-файл через Telegram Bot API (только stdlib)."""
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
                f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode()
        )
        chunks.append(content)
        chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())

        request = urllib.request.Request(
            f"{TELEGRAM_API}/bot{self.token}/{method}",
            data=b"".join(chunks),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            description = ""
            try:
                description = str(json.loads(exc.read().decode("utf-8")).get("description") or "")
            except Exception:
                pass
            raise TelegramError(f"{method}: HTTP {exc.code} {safe_text(description)}") from exc
        except Exception as exc:
            # В исключении может быть URL с токеном — наружу только тип ошибки.
            raise TelegramError(f"{method}: {type(exc).__name__}") from exc
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body.get("result")

    def api_document(
        self,
        chat_id: int,
        path: Path,
        caption: str,
        keyboard: dict[str, Any] | None = None,
        content_type: str = "application/vnd.android.package-archive",
    ) -> str:
        """Отправить файл (по умолчанию APK) через sendDocument; вернуть file_id."""
        if not path.is_file():
            raise TelegramError(f"APK не найден: {path.name}")
        result = self._upload(
            "sendDocument", "document", path.name, content_type, path.read_bytes(),
            chat_id, caption, keyboard, timeout=120,
        )
        return str((result or {}).get("document", {}).get("file_id") or "")

    def api_document_file_id(
        self,
        chat_id: int,
        file_id: str,
        caption: str,
        keyboard: dict[str, Any] | None = None,
    ) -> None:
        """Отправить уже загруженный файл по Telegram file_id (без повторной загрузки)."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "document": file_id,
            "caption": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if keyboard:
            payload["reply_markup"] = keyboard
        self.api("sendDocument", payload)

    def api_download_file(self, file_id: str) -> bytes:
        """Скачать документ по Telegram file_id (для восстановления #autobackup)."""
        file_id = str(file_id or "").strip()
        if not file_id:
            raise TelegramError("file_id бэкапа не задан")
        info = self.api("getFile", {"file_id": file_id}) or {}
        path = str((info or {}).get("file_path") or "")
        if not path:
            raise TelegramError("Telegram не вернул путь к файлу бэкапа")
        request = urllib.request.Request(
            f"{TELEGRAM_API}/file/bot{self.token}/{urllib.parse.quote(path, safe='/')}"
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except Exception as exc:
            # URL содержит токен — в лог только тип ошибки.
            raise TelegramError(f"getFile: {type(exc).__name__}") from exc

    def api_photo(
        self,
        chat_id: int,
        path: Path,
        caption: str,
        keyboard: dict[str, Any] | None = None,
    ) -> None:
        """Отправить картинку через sendPhoto. APK остаётся на sendDocument."""
        if not path.is_file():
            raise TelegramError(f"Изображение не найдено: {path.name}")
        if len(caption) > 1024:
            raise TelegramError("caption sendPhoto превышает 1024 символа")
        self._upload(
            "sendPhoto", "photo", path.name, "image/png", path.read_bytes(),
            chat_id, caption, keyboard, timeout=20,
        )

    # ------------------------------------------------------------------ plans

    def refresh_plans(self, force: bool = False) -> None:
        if not force and time.time() - self._plans_fetched_at < 3600:
            return
        try:
            payload = self.worker.plans()
        except WorkerError as exc:
            logger.warning("тарифы не получены, работаю на локальной копии: %s", safe_text(exc))
            return
        plans = payload.get("plans")
        if isinstance(plans, list) and plans:
            self.plans = [plan for plan in plans if isinstance(plan, dict)]
            self.trial_days = int(payload.get("trial_days") or 3)
            links = payload.get("links")
            if isinstance(links, dict):
                merged = dict(self.download_links)
                merged.update({str(k): str(v) for k, v in links.items() if v})
                self.download_links = merged
            self._plans_fetched_at = time.time()

    def plan(self, plan_id: str) -> dict[str, Any] | None:
        found = plan_by_id(self.plans, plan_id)
        return dict(found) if found else None

    # ------------------------------------------------------- promo / referral

    def _effective_plan(
        self, plan_id: str, user_id: int = 0, promo: str = ""
    ) -> tuple[dict[str, Any] | None, str, int]:
        """Тариф с учётом промокода: (тариф, код, бонусные дни)."""
        plan = self.plan(plan_id)
        if plan is None:
            return None, "", 0
        code = promo_code(promo) if promo else ""
        if not code and user_id:
            code = promo_code(self.store.get_user_promo(int(user_id)))
        if not code:
            return plan, "", 0
        row = self.store.get_promo(code, int(user_id))
        if row is None:
            if user_id and self.store.get_user_promo(int(user_id)) == code:
                self.store.clear_user_promo(int(user_id))
            return plan, "", 0
        discounted = apply_promo_to_plan(plan, dict(row))
        return discounted, code, int(discounted.get("bonus_days") or 0)

    @staticmethod
    def _promo_from_payload(value: Any) -> str:
        raw = str(value or "").strip()
        parsed = parse_payment_payload_ex(raw)
        if parsed is not None:
            return promo_code(parsed[3])
        return promo_code(raw)

    def _get_bot_username(self) -> str:
        if self._bot_username:
            return self._bot_username
        try:
            me = self.api("getMe", {})
        except Exception as exc:  # ссылка без username — не критично
            logger.info("getMe недоступен: %s", safe_text(exc))
            return ""
        if isinstance(me, dict):
            self._bot_username = str(me.get("username") or "").strip().lstrip("@")
        return self._bot_username

    def _referral_link(self, user_id: int) -> str:
        return referral_link(self._get_bot_username(), int(user_id))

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
        expires_unix = int(info.get("expires_unix") or info.get("exp") or 0)
        days_left = int(info.get("days_left") or 0)
        if expires_unix and days_left <= 0:
            import time as _time
            rem = expires_unix - int(_time.time())
            days_left = max(0, (rem + 86399) // 86400) if rem > 0 else 0
        self._licenses[str(user_id)] = {
            "token": token,
            "device": device,
            "expires_on": str(info.get("expires_on") or ""),
            "expires_unix": expires_unix,
            "days_left": days_left,
            "plan": str(info.get("plan") or ""),
            "issued_at": int(info.get("issued_at") or 0),
            "reminded_for": "",
            "operator": str(previous.get("operator") or ""),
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
                    logger.warning("напоминание %s отложено: %s", chat_id, safe_text(exc))
                    continue
                kind = "expired"
            else:
                days_left = int(info.get("days_left") or 0)
                expires_on = str(info.get("expires_on") or expires_on)
                if days_left > max(7, self._reminder_days):
                    continue

            # Две вехи: за неделю и за три дня. Маркер включает этап, поэтому
            # повторное напоминание не теряется при смене числа дней.
            stage = 7 if days_left > self._reminder_days else self._reminder_days
            marker = f"{kind}:{expires_on}:{stage}"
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
        promo: str = "",
        extra_days: int = 0,
        external_id: str = "",
        provider: str = "",
    ) -> None:
        self._pending[charge_id] = {
            "plan": plan_id,
            "device": device,
            "chat_id": chat_id,
            "buyer_id": buyer_id,
            "external_id": str(external_id),
            "provider": str(provider),
            "promo": promo_code(promo),
            "extra_days": max(0, min(365, int(extra_days or 0))),
            "attempts": 0,
            "created_at": int(time.time()),
        }
        self._save_pending()

    def _notify_admins_payment(
        self, plan_id: str, device: str, buyer_id: int, provider: str, amount: Any = ""
    ) -> None:
        """Оплата видна оператору сразу; ссылку/лицензию в лог не пишем."""
        admins = set(self.store.admins())
        if self.admin_telegram_id:
            admins.add(int(self.admin_telegram_id))
        if not admins:
            return
        title = PAYMENT_TITLES.get(str(provider), str(provider))
        amount_text = f" — {html.escape(str(amount))}" if amount else ""
        text = (
            f"💰 <b>Новая опла TASKO VPN</b>\n"
            f"Тариф: <code>{html.escape(str(plan_id))}</code>, "
            f"устройство: {html.escape(str(device))}\n"
            f"Способ: {html.escape(title)}{amount_text}\n"
            f"Покупатель: <code>{int(buyer_id)}</code>"
        )
        for admin_id in admins:
            if admin_id <= 0:
                continue
            try:
                self._send(admin_id, text)
            except TelegramError as exc:
                logger.warning("админу %s не отправлено уведомление: %s", admin_id, exc)

    def _fulfill_pending(self, force: bool = False) -> int:
        """Выдаёт лицензии по оплаченным счетам, которые не удалось выдать сразу.

        Воркер на тарифе Netrun Free засыпает без трафика и на первый запрос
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
            extra_days = max(0, min(365, int(entry.get("extra_days") or 0)))
            try:
                # Старые worker-клиенты принимают только два аргумента:
                # без бонуса поведение остаётся прежним.
                info = (
                    self.worker.issue(plan_id, device, extra_days=extra_days)
                    if extra_days
                    else self.worker.issue(plan_id, device)
                )
            except WorkerError as exc:
                if exc.status == 0 or exc.status >= 500:
                    entry["attempts"] = int(entry.get("attempts") or 0) + 1
                    entry["last_error"] = str(exc)[:200]
                    logger.warning("платёж %s ждёт воркер: %s", charge_id, safe_text(exc))
                    continue
                logger.error("платёж %s: постоянная ошибка: %s", charge_id, safe_text(exc))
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
            provider_name = str(entry.get("provider") or "")
            external_id = str(entry.get("external_id") or "")
            if provider_name and external_id:
                paid_row = self.store.find_by_external(provider_name, external_id)
                if paid_row:
                    self.store.set_license_token(int(paid_row["id"]), token)
            if chat_id:
                self._send_license(chat_id, token, info, device, buyer_id)
            self._notify_admins_payment(
                plan_id,
                device,
                buyer_id,
                charge_id.split(":", 1)[0],
                entry.get("amount", ""),
            )
            self._pending.pop(charge_id, None)
            delivered += 1
            logger.info("платёж %s выдан (попыток: %s)", charge_id, entry.get("attempts"))

        self._save_pending()
        if delivered:
            # Сразу после выдачи сохраняем состояние, чтобы не потерять платёж.
            self._auto_backup(force=True)
        return delivered

    # ---------------------------------------------------------------- polling

    def run(self) -> None:
        self.refresh_plans(force=True)
        self.start_webhook_server()
        offset = 0
        logger.info("бот запущен, ожидаю сообщения")
        # h1cloud/long-polling: webhook не используется (Netrun), конфликт 409 не возникает.
        try:
            self.api("deleteWebhook", {"drop_pending_updates": False})
            logger.info("Telegram webhook отключён (long polling mode)")
        except Exception as exc:
            logger.warning("не удалось отключить webhook: %s", safe_exception(exc))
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
                self._auto_backup()
            except Exception:  # бэкап не должен мешать приёму сообщений
                logger.exception("не удалось выполнить автобэкап")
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
                logger.warning("вебхук %s отклонён: %s", safe_webhook_path(path), exc)
                return 401, '{"error":"unauthorized"}'
            if event is None:
                return 200, '{"status":"ignored"}'
            if event.status == "paid":
                self._accept_provider_payment(provider, event)
            elif event.status == "canceled":
                row = self.store.find_by_external(provider.name, event.external_id)
                if row:
                    self._handle_canceled_payment(
                        row, str(getattr(event, "raw_status", "") or "")
                    )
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
        plan_id = str(row["plan_id"])
        device = str(row["device"])
        buyer_id = int(row["user_id"])
        promo = self._promo_from_payload(row["payload"])
        _plan, code, bonus_days = self._effective_plan(plan_id, buyer_id, promo)
        if code and self.store.use_promo(code, buyer_id, int(row["id"])):
            self.store.clear_user_promo(buyer_id)
        extra_days = bonus_days + self.store.take_referral_bonus(buyer_id)
        self._queue_payment(
            charge_id,
            plan_id,
            device,
            int(row["chat_id"]),
            buyer_id,
            promo=code,
            extra_days=extra_days,
            external_id=event.external_id,
            provider=provider.name,
        )
        self._pending[charge_id]["amount"] = str(row["amount"])
        self._save_pending()
        self._credit_referrer(buyer_id)
        self._fulfill_pending(force=True)
        return True

    def _handle_canceled_payment(self, row: Any, raw_status: str = "") -> None:
        """Единая обработка отмены/возврата из webhook, polls и кнопки проверки."""
        row_id = int(row["id"])
        external_id = str(row["external_id"] or "")
        if str(row["status"]) == "canceled" and raw_status == "refunded":
            already = self.store.conn.execute(
                "SELECT 1 FROM events WHERE payment_id=? AND event='revoked' LIMIT 1",
                (row_id,),
            ).fetchone()
            if already:
                return
        self.store.set_status(row_id, "canceled")
        self.store.log(row_id, "canceled", external_id)
        if raw_status != "refunded":
            return
        issued = str(row["license_token"] or "") if "license_token" in row.keys() else ""
        if not issued:
            return
        try:
            self.worker.revoke(issued)
        except WorkerError as exc:
            logger.warning("не удалось отозвать лицензию после refund: %s", safe_text(exc))
        else:
            self.store.log(row_id, "revoked", external_id)

    def _credit_referrer(self, buyer_id: int) -> None:
        """Первая покупка друга даёт пригласившему бонус к следующей лицензии."""
        referrer_id = self.store.referred_by(int(buyer_id))
        if not referrer_id or referrer_id == int(buyer_id):
            return
        if self.store.paid_count_for_user(int(buyer_id)) != 1:
            return
        self.store.add_referral_bonus(referrer_id, REFERRAL_BONUS_DAYS)
        try:
            self._send(
                referrer_id,
                f"👥 Ваш друг (ID <code>{int(buyer_id)}</code>) оформил подписку. "
                f"К вашей следующей лицензии добавлено +{REFERRAL_BONUS_DAYS} дн.",
            )
        except TelegramError as exc:
            logger.info("рефереру %s не отправлено уведомление: %s", referrer_id, exc)

    def poll_provider_payments(self) -> int:
        """Резервный путь без настроенного домена: спрашиваем статус у API сами."""
        accepted = 0
        for row in self.store.pending():
            provider = self.providers.get(str(row["provider"]))
            if provider is None or not provider.configured():
                continue
            status, raw_status = provider.status_details(str(row["external_id"]))
            if status == "paid":
                event = WebhookEvent(
                    str(row["external_id"]), "paid", str(row["amount"]), str(row["currency"])
                )
                if self._accept_provider_payment(provider, event):
                    accepted += 1
            elif status == "canceled":
                self._handle_canceled_payment(row, raw_status)
        return accepted

    def reconcile_stars(self, older_than: int = 3600) -> int:
        """Stars не имеют статус API: сообщаем о зависших инвойсах для сверки."""
        rows = self.store.pending_stars(limit=50, older_than=older_than)
        if not rows:
            return 0
        ids = ", ".join(str(row["external_id"]) for row in rows[:10])
        logger.warning(
            "Неподтверждённых Stars-инвойсов старше %s ч: %s (%s)",
            max(1, older_than // 3600),
            len(rows),
            ids,
        )
        return len(rows)

    def on_pay_method(
        self,
        chat_id: int,
        user_id: int,
        method: str,
        plan_id: str,
        device: str,
    ) -> None:
        self.refresh_plans()
        plan, promo, _bonus_days = self._effective_plan(plan_id, user_id)
        if plan is None:
            self._send_visual(
                chat_id, "Тариф не найден, откройте меню заново.",
                main_keyboard(self.support_url), "plans",
            )
            return
        provider = self.providers.get(method)
        if provider is None or not provider.configured():
            self._send_visual(
                chat_id,
                "Этот способ оплаты сейчас недоступен. Выберите другой:",
                payment_method_keyboard(plan_id, device),
                "payment",
            )
            return
        try:
            result = provider.create_payment(plan, device, chat_id, user_id, promo=promo)
        except Exception as exc:
            logger.warning("счёт %s не создан: %s", method, safe_text(exc))
            self._send(
                chat_id,
                "Не удалось создать счёт. Попробуйте другой способ оплаты.",
                payment_method_keyboard(plan_id, device),
            )
            return
        if method == PAY_STARS:
            return  # счёт уже показан сообщением sendInvoice
        text = (
            f"Счёт на <b>{plan['title']}</b> ({device_title(device)}) создан.\n"
            f"Сумма: <b>{result.amount} {result.currency}</b>\n\n"
            "Оплатите и нажмите «Проверить оплату» — лицензия придёт сюда же."
        )
        self._send_visual(
            chat_id,
            text,
            payment_link_keyboard(result.url) if result.url else check_keyboard(result.row_id),
            "payment",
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
            self._send(chat_id, "Счёт не найден. Оформите новый.", main_keyboard(self.support_url))
            return
        provider = self.providers.get(str(row["provider"]))
        if provider is None or not provider.configured():
            self._send(chat_id, "Проверка недоступна, попробуйте позже.", main_keyboard(self.support_url))
            return
        status, raw_status = provider.status_details(str(row["external_id"]))
        if status == "paid":
            self._accept_provider_payment(
                provider,
                WebhookEvent(
                    str(row["external_id"]), "paid", str(row["amount"]), str(row["currency"])
                ),
            )
            self._send(chat_id, "Оплата подтверждена — лицензия уже отправлена.")
        elif status == "canceled":
            self._handle_canceled_payment(row, raw_status)
            self._send(chat_id, "Счёт отменён. Оформите новый.", main_keyboard(self.support_url))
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
        """Одноразовый bootstrap-админ только при явном ALLOW_FIRST_ADMIN_CLAIM=1.

        По умолчанию первый попавшийся Telegram-пользователь НЕ получает
        права администратора: иначе `/admin` был бы privilege escalation.
        """
        if not user_id or self.admin_telegram_id or self._is_admin(user_id):
            return
        if os.getenv("ALLOW_FIRST_ADMIN_CLAIM", "").strip().lower() not in {"1", "true", "yes"}:
            logger.warning(
                "ADMIN_TELEGRAM_ID не задан; /admin недоступен "
                "(для bootstrap задайте ALLOW_FIRST_ADMIN_CLAIM=1)"
            )
            return
        self.admin_telegram_id = user_id
        self.store.add_admin(user_id)
        logger.warning("админ назначен через ALLOW_FIRST_ADMIN_CLAIM: %s", user_id)

    # ------------------------------------------------------- subscription gate

    def _is_subscribed(self, user_id: int) -> bool:
        """Проверка подписки на обязательный канал.

        При сетевой ошибке или отсутствии прав бота пропускаем пользователя:
        гейт не должен блокировать бот, если Telegram временно недоступен.
        """
        channel = self.required_channel_id
        if not channel or not user_id:
            return True
        try:
            member = self.api(
                "getChatMember", {"chat_id": channel, "user_id": user_id}
            )
        except TelegramError as exc:
            logger.warning("не удалось проверить подписку на канал: %s", exc)
            return True
        status = str((member or {}).get("status") or "")
        if status in ("creator", "administrator", "member"):
            return True
        if status == "restricted":
            return bool((member or {}).get("is_member"))
        return False

    def _gate_subscription(
        self, chat_id: int, user_id: int, callback_data: str = ""
    ) -> bool:
        """True — можно продолжать; False — показан экран подписки."""
        if not self.required_channel_id or not chat_id:
            return True
        if callback_data == "sub:check":
            return True
        if callback_data.startswith("admin:"):
            return True
        if self._is_admin(user_id) or self._is_subscribed(user_id):
            return True
        try:
            self._send_visual(
                chat_id,
                subscribe_text(),
                subscribe_keyboard(self.required_channel_id),
                "welcome",
            )
        except TelegramError as exc:
            logger.warning("не удалось показать экран подписки: %s", exc)
        return False

    def _admin_stats(self, chat_id: int) -> None:
        stats = self.store.stats()
        counts = stats["counts"]
        providers = stats["providers"]
        revenue = stats["revenue"]
        active = sum(1 for entry in self._licenses.values() if int(entry.get("days_left") or 0) > 0)
        lines = [
            "📊 <b>Сводка TASKO VPN</b>",
            f"Аккаунтов с лицензией: {len(self._licenses)}",
            f"Активных подписок: {active}",
            f"Оплачено счетов: {counts.get('paid', 0)}",
            f"Ожидают подтверждения: {counts.get('pending', 0)}",
            f"В очереди выдачи: {len(self._pending)}",
            "Каналы оплаты:",
        ]
        for name in (PAY_STARS, PAY_SBP, PAY_CRYPTO, PAY_PLATEGA_CARD, PAY_PLATEGA_SBP):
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
                for name in (PAY_STARS, PAY_SBP, PAY_CRYPTO, PAY_PLATEGA_CARD)
            )
        )
        last_backup = self.store.get_setting("last_backup_at")
        if last_backup:
            try:
                when = datetime.fromtimestamp(int(last_backup)).strftime("%d.%m.%Y %H:%M")
                lines.append(f"Последний бэкап: {when}")
            except (TypeError, ValueError, OSError):
                pass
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

    def _restore_data_dir_if_needed(self) -> bool:
        """Восстановить пустой DATA_DIR: сначала Gist, потом Telegram #autobackup."""
        if self.data_dir is None:
            return False
        blob = b""
        source = "Gist"
        if self._gist.configured:
            try:
                blob = self._gist.download() or b""
            except Exception as exc:
                # Токен может быть в тексте ошибки — наружу только тип.
                logger.warning("Gist: восстановление недоступно (%s)", type(exc).__name__)
        if not blob and self._gist.configured:
            try:
                meta = self._gist.download_meta()
                file_id = str(meta.get("telegram_file_id") or "").strip()
                if file_id:
                    blob = self.api_download_file(file_id)
                    source = "Telegram #autobackup"
            except Exception as exc:
                logger.warning("Telegram: восстановление недоступно (%s)", type(exc).__name__)
        if not blob:
            return False
        try:
            plaintext = decrypt_archive(blob, self._backup_secret())
        except Exception as exc:
            logger.warning("%s: архив не расшифрован (%s)", source, type(exc).__name__)
            return False
        try:
            count = extract_data_archive(plaintext, self.data_dir)
        except Exception as exc:
            logger.warning("%s: архив не распакован (%s)", source, type(exc).__name__)
            return False
        logger.info("DATA_DIR восстановлен из %s: файлов %s", source, count)
        return count > 0

    def _send_backup_archive(self, archive: Path, caption: str, encrypted: bool = False) -> str:
        """Отправить архив в чат бэкапов; вернуть Telegram file_id если есть."""
        chat_id = self.backup_chat_id or self.admin_telegram_id
        if not chat_id:
            return ""
        digest = archive_sha256(archive)
        file_id = self._file_ids.get(digest)
        if file_id:
            try:
                self.api_document_file_id(chat_id, file_id, caption)
                return file_id
            except TelegramError as exc:
                # Устаревший file_id перезагружаем архивом.
                logger.warning("file_id бэкапа не сработал: %s", type(exc).__name__)
                self._file_ids.remove(digest)
        file_id = self.api_document(
            chat_id,
            archive,
            caption,
            None,
            content_type="application/octet-stream" if encrypted else "application/gzip",
        )
        if file_id:
            self._file_ids.set(digest, file_id)
        return file_id

    def _auto_backup(self, force: bool = False) -> bool:
        """Каждые ~30 минут и после оплаты: архив DATA_DIR в Telegram + Gist."""
        if self.data_dir is None:
            return False
        now = time.time()
        if not force and now - self._last_auto_backup_at < self._backup_interval:
            return False
        secret = self._backup_secret()
        if not secret:
            logger.warning("автобэкап пропущен: нет ключа шифрования")
            return False
        try:
            with tempfile.TemporaryDirectory(prefix="taskovpn-autobackup-") as tmp:
                archive = create_data_archive(self.data_dir, tmp)
                encrypted = encrypt_archive(archive.read_bytes(), secret)
                enc_path = archive.with_name(
                    archive.name.replace(".tar.gz", "") + BACKUP_ENC_EXT
                )
                enc_path.write_bytes(encrypted)
                file_id = self._send_backup_archive(
                    enc_path, "#autobackup TASKO VPN: DATA_DIR (шифрованный)", encrypted=True
                )
                if self._gist.configured:
                    self._gist.upload(encrypted, file_id)
            self._last_auto_backup_at = now
            self.store.set_setting("last_autobackup_at", str(int(now)))
            return True
        except Exception as exc:
            # Имя файла/чат/токен в лог не попадают.
            logger.warning("автобэкап DATA_DIR не удался: %s", type(exc).__name__)
            return False

    def _admin_backup(self, chat_id: int) -> None:
        """Зашифрованный архив состояния бота тем же sendDocument, что и APK."""
        secret = self._backup_secret()
        if not secret:
            self._send(chat_id, "Бэкап недоступен: не задан ключ шифрования.", admin_keyboard())
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        with tempfile.TemporaryDirectory(prefix="shieldvpn-backup-") as tmp:
            folder = Path(tmp)
            archive = folder / f"shieldvpn-{stamp}.tar.gz"
            db_copy = folder / "payments.sqlite3"
            target = sqlite3.connect(str(db_copy))
            try:
                self.store.conn.backup(target)
            finally:
                target.close()
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(db_copy, arcname="payments.sqlite3")
                for label, path in (
                    ("processed.json", self.processed_path),
                    ("licenses.json", self.licenses_path),
                    ("pending.json", self.pending_path),
                ):
                    if path and Path(path).is_file():
                        tar.add(Path(path), arcname=label)
            self.store.set_setting("last_backup_at", str(int(time.time())))
            encrypted = encrypt_archive(archive.read_bytes(), secret)
            enc_path = folder / f"shieldvpn-{stamp}{BACKUP_ENC_EXT}"
            enc_path.write_bytes(encrypted)
            self.api_document(
                chat_id,
                enc_path,
                f"💾 <b>Бэкап TASKO VPN</b> от {stamp}.\n"
                "Архив зашифрован ключом LICENSE_SECRET. "
                "В архиве: платежи, обработанные счета, лицензии и очередь выдачи.",
                None,
                content_type="application/octet-stream",
            )
        logger.info("админу %s отправлен зашифрованный бэкап состояния", chat_id)

    def _admin_revoke(self, chat_id: int, target: str) -> None:
        """Отзывает лицензию по токену или Telegram ID, не печатая токен в логах."""
        target = target.strip()
        token = ""
        if target.upper().startswith("SVS1") and re.fullmatch(r"SVS1[A-Za-z0-9._-]{10,}", target):
            token = target
        else:
            tg_id = target.lstrip("@")
            if not tg_id.isdigit():
                self._send(
                    chat_id,
                    "Укажите токен SVS1… или числовой Telegram ID.",
                    admin_keyboard(),
                )
                return
            stored = self._licenses.get(tg_id) or {}
            token = _token_from(stored)
            if not token:
                self._send(chat_id, "У этого Telegram ID нет сохранённой лицензии.", admin_keyboard())
                return
        try:
            self.worker.revoke(token)
        except WorkerError as exc:
            self._send(chat_id, f"Воркер отказал: {safe_text(exc)}", admin_keyboard())
            return
        for user_id, stored in list(self._licenses.items()):
            if _token_from(stored) == token:
                self._licenses.pop(user_id, None)
        self._save_licenses()
        self._send(chat_id, "Лицензия отозвана.", admin_keyboard())
        logger.info("админ отозвал лицензию")

    def _admin_promo(self, chat_id: int, args: list[str]) -> None:
        if len(args) < 2 or args[1].lower() == "list":
            rows = self.store.list_promos(20)
            lines = ["🎟 <b>Промокоды</b>"]
            for row in rows:
                lines.append(
                    f"<code>{html.escape(str(row['code']))}</code>: "
                    f"-{int(row['percent'])}%, +{int(row['bonus_days'])} дн., "
                    f"{int(row['used'])}/{int(row['max_uses'] or 0)}, "
                    f"{'on' if int(row['active']) else 'off'}"
                )
            if len(lines) == 1:
                lines.append("Промокодов нет.")
            self._send(chat_id, "\n".join(lines), admin_keyboard())
            return
        action = args[1].lower()
        if action in ("off", "delete", "del") and len(args) >= 3:
            code = promo_code(args[2])
            changed = (
                self.store.disable_promo(code)
                if action == "off"
                else self.store.delete_promo(code)
            )
            self._send(
                chat_id,
                f"Промокод <code>{html.escape(code)}</code> "
                + ("отключён" if changed else "не найден") + ".",
                admin_keyboard(),
            )
            return
        if action != "add" or len(args) < 4:
            self._send(chat_id, admin_help_text(self.plans), admin_keyboard())
            return
        code = promo_code(args[2])
        percent = bounded_int(args[3], 1, PROMO_MAX_PERCENT, 0)
        days = bounded_int(args[4], 0, PROMO_MAX_DAYS, 0) if len(args) > 4 else 0
        uses = bounded_int(args[5], 0, 10000, 0) if len(args) > 5 else 0
        if not code or not percent:
            self._send(
                chat_id,
                "Формат: <code>/admin promo add CODE 10 [дни] [лимит]</code>, "
                f"скидка 1–{PROMO_MAX_PERCENT}%.",
                admin_keyboard(),
            )
            return
        self.store.add_promo(code, percent, days, uses)
        self._send(
            chat_id,
            f"Готово: <code>{html.escape(code)}</code> — −{percent}%, "
            f"+{days} дн., лимит {uses or 'без ограничений'}.",
            admin_keyboard(),
        )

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
            caption = "<b>TASKO VPN для Android</b> — установочный APK во вложении."
            if token:
                caption += (
                    "\n\nПосле установки вставьте ссылку активации:\n"
                    f"<code>{activation_url(self.public_base_url, token)}</code>"
                )
            # APK остаётся файлом; картинка — дополнительный визуальный ряд.
            photo = self.photos.get("android")
            if photo is not None and photo.is_file():
                try:
                    self.api_photo(chat_id, photo, "🤖 TASKO VPN для Android")
                except TelegramError as exc:
                    logger.warning("не удалось отправить фото Android: %s", exc)
            digest = archive_sha256(self.apk_path)
            cached = self._file_ids.get(digest)
            if cached:
                try:
                    self.api_document_file_id(
                        chat_id, cached, caption, client_keyboard()
                    )
                    return
                except TelegramError as exc:
                    logger.warning(
                        "file_id APK не сработал: %s", type(exc).__name__
                    )
                    self._file_ids.remove(digest)
            file_id = self.api_document(
                chat_id, self.apk_path, caption, client_keyboard()
            )
            if file_id:
                self._file_ids.set(digest, file_id)
            return
        if not token:
            self._send_visual(
                chat_id,
                "Откройте «Моя подписка», чтобы получить ссылку.",
                client_keyboard(),
                "iphone",
            )
            return
        plmn = str(stored.get("operator") or "")
        self._send_visual(
            chat_id,
            platform_text(client, token, self.public_base_url, self.incy_url, plmn),
            operator_keyboard(plmn),
            "iphone",
        )

    # ------------------------------------------------------------------ router

    def handle_update(self, update: dict[str, Any]) -> None:
        if "pre_checkout_query" in update:
            self.on_pre_checkout(update["pre_checkout_query"])
            return
        if "callback_query" in update:
            callback = update["callback_query"]
            message = callback.get("message") or {}
            chat_id = int((message.get("chat") or {}).get("id") or 0)
            user_id = int((callback.get("from") or {}).get("id") or 0)
            data = str(callback.get("data") or "")
            if not self._gate_subscription(chat_id, user_id, data):
                callback_id = str(callback.get("id") or "")
                if callback_id:
                    try:
                        self.api(
                            "answerCallbackQuery",
                            {
                                "callback_query_id": callback_id,
                                "text": "Сначала подпишитесь на канал TASKO VPN",
                            },
                        )
                    except TelegramError as exc:
                        logger.warning("не удалось подтвердить кнопку: %s", exc)
                return
            self.on_callback(callback)
            return
        message = update.get("message") or {}
        if not message:
            return
        if message.get("successful_payment"):
            self.on_successful_payment(message)
            return
        chat_id = int((message.get("chat") or {}).get("id") or 0)
        user_id = int((message.get("from") or {}).get("id") or 0)
        text = str(message.get("text") or "").strip()
        # /admin должен работать даже до подписки: первый админ назначается здесь.
        is_admin_command = text.lower().startswith("/admin")
        if not is_admin_command and not self._gate_subscription(chat_id, user_id):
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

    def _send_visual(
        self,
        chat_id: int,
        text: str,
        keyboard: dict[str, Any] | None,
        photo: str,
    ) -> None:
        """Отправить картинку; короткий текст уходит подписью, длинный — отдельно.

        Фото — best-effort: при отсутствии файла или ошибке Telegram пользователь
        всё равно получает обычное сообщение со ссылкой активации и кнопками.
        """
        path = self.photos.get(photo)
        if path is not None and path.is_file():
            try:
                if len(text) <= PHOTO_CAPTION_LIMIT:
                    self.api_photo(chat_id, path, text, keyboard)
                    return
                self.api_photo(chat_id, path, PHOTO_CAPTIONS.get(photo, "TASKO VPN"))
            except TelegramError as exc:
                logger.warning("не удалось отправить фото %s: %s", photo, exc)
        self._send(chat_id, text, keyboard)

    def _menu_text(self, user_id: int = 0) -> str:
        """Единый рендер главного экрана: /start, «В меню» и старые кнопки."""
        text = start_text(self.plans, self.trial_days)
        if user_id:
            stored = self._licenses.get(str(user_id)) or {}
            days_left = int(stored.get("days_left") or 0)
            expires_unix = int(stored.get("expires_unix") or 0)
            remaining = expires_unix - int(__import__("time").time()) if expires_unix else days_left * 86400
            if remaining > 0:
                text += "\n\n" + subscription_status_text(
                    days_left, str(stored.get("expires_on") or ""), expires_unix
                )
        return text

    def _backup_secret(self) -> str:
        """Ключ шифрования бэкапа: только LICENSE_SECRET, без Address fallback."""
        return os.getenv("LICENSE_SECRET", "").strip()

    def _site_auth(self, user_id: int) -> str:
        """Подписанный вход в веб-кабинет (без пароля и без новых секретов)."""
        secret = (
            os.getenv("LICENSE_SECRET", "").strip()
            or os.getenv("BOT_TOKEN", "").strip()
            or self.token
        )
        return make_site_auth(secret, user_id)

    def _site_link(self, user_id: int) -> str:
        base = str(self.public_base_url or "").rstrip("/")
        if not base:
            return ""
        return f"{base}/?auth={urllib.parse.quote(self._site_auth(user_id))}"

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

        if user_id in self._awaiting_revoke and not lowered.startswith("/"):
            self._awaiting_revoke.discard(user_id)
            if not self._is_admin(user_id):
                self._send(chat_id, "Команда доступна только администратору.")
                return
            if text.lower() in ("отмена", "cancel"):
                self._send(chat_id, "Отзыв отменён.", admin_keyboard())
                return
            self._admin_revoke(chat_id, text)
            return

        if user_id in self._awaiting_issue:
            step = self._awaiting_issue.pop(user_id, {})
            if text.lower() in ("отмена", "cancel"):
                self._send(chat_id, "Выдача отменена.", admin_keyboard())
                return
            try:
                target_id = int(text)
            except ValueError:
                self._send(chat_id, "Нужен числовой Telegram ID. Попробуйте ещё раз.")
                return
            if not self._is_admin(user_id):
                self._send(chat_id, "Команда доступна только администратору.")
                return
            self._finish_admin_issue(chat_id, step, target_id or user_id)
            return

        if user_id in self._awaiting_promo and not lowered.startswith("/"):
            self._awaiting_promo.discard(user_id)
            code = promo_code(text)
            row = self.store.get_promo(code, user_id) if code else None
            if row is None:
                self._send(
                    chat_id,
                    "Промокод не найден, уже использован или закончился. "
                    "Проверьте написание и попробуйте ещё раз.",
                    promo_keyboard(),
                )
                return
            self.store.set_user_promo(user_id, code)
            self._send(
                chat_id,
                promo_text(code, int(row["percent"]), int(row["bonus_days"] or 0)),
                promo_keyboard(),
            )
            return

        if lowered.startswith("/promo"):
            parts = text.split(None, 1)
            if len(parts) == 2:
                code = promo_code(parts[1])
                row = self.store.get_promo(code, user_id) if code else None
                if row is not None:
                    self.store.set_user_promo(user_id, code)
                    self._send(
                        chat_id,
                        promo_text(code, int(row["percent"]), int(row["bonus_days"] or 0)),
                        promo_keyboard(),
                    )
                    return
            self._awaiting_promo.add(user_id)
            self._send(chat_id, "Пришлите промокод сообщением (3–24 буквы или цифры).")
            return

        if lowered.startswith("/start") or lowered.startswith("/menu"):
            referrer_id = parse_start_referral(text)
            if referrer_id and referrer_id != user_id:
                if self.store.add_referral(user_id, referrer_id):
                    self._send(
                        chat_id,
                        f"👥 Вы пришли по приглашению пользователя <code>{referrer_id}</code>. "
                        f"За вашу первую покупку он получит +{REFERRAL_BONUS_DAYS} дн.",
                    )
            self._send_visual(
                chat_id,
                self._menu_text(user_id),
                main_keyboard(self.support_url),
                "welcome",
            )
            return
        if lowered.startswith("/renew") or lowered.startswith("/extend"):
            self._send_visual(
                chat_id,
                "Выберите устройство и тариф для продления:",
                device_keyboard("buy"),
                "plans",
            )
            return
        if lowered.startswith("/cabinet"):
            self.on_cabinet(chat_id, user_id)
            return
        if lowered.startswith("/history"):
            self.on_history(chat_id, user_id)
            return
        if lowered.startswith("/referral"):
            self.on_referral(chat_id, user_id)
            return
        if lowered.startswith("/help"):
            self._send_visual(
                chat_id,
                "Выберите устройство:",
                device_keyboard("help"),
                "support",
            )
            return
        if lowered.startswith("/faq"):
            self._send_visual(
                chat_id,
                faq_text("list", self.support_url),
                faq_keyboard("list", self.support_url),
                "support",
            )
            return
        if lowered.startswith("/site"):
            link = self._site_link(user_id)
            keyboard = {
                "inline_keyboard": [[{"text": "Открыть сайт", "url": link}]] if link else []
            }
            self._send_visual(
                chat_id,
                (
                    "Веб-кабинет TASKO VPN: подписка, статус, история, промокоды "
                    "и скачивание приложения. Ссылка привязана к вашему аккаунту "
                    "и действует 30 дней."
                    if link
                    else "Веб-кабинет ещё не настроен на сервере."
                ),
                keyboard,
                "welcome",
            )
            return
        if lowered.startswith("/admin"):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_admin(chat_id, user_id, text)
            return
        if lowered.startswith("/buy") or lowered.startswith("/subscribe"):
            self._send_visual(
                chat_id,
                "Выберите устройство:",
                device_keyboard("buy"),
                "plans",
            )
            return
        if lowered.startswith("/mine") or lowered.startswith("/my"):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_my_subscription(chat_id, user_id)
            return
        if LICENSE_RE.search(text):
            user_id = int((message.get("from") or {}).get("id") or 0)
            self.on_license_text(chat_id, text, user_id)
            return

        self._send_visual(
            chat_id,
            "Я помогу оформить подписку TASKO VPN.\n\n"
            "• /start — меню и тарифы\n"
            "• /buy — купить подписку\n"
            "• /mine — моя подписка\n"
            "• /help — как подключиться\n"
            "• /faq — вопросы и ответы\n\n"
            "Если у вас уже есть ссылка активации, просто отправьте её сообщением.",
            main_keyboard(self.support_url),
            "welcome",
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
        try:
            self._auto_backup(force=True)
        except Exception:
            logger.warning("не удалось выполнить автобэкап")

    # --------------------------------------------------------------- account

    def on_my_subscription(self, chat_id: int, user_id: int) -> None:
        stored = self._licenses.get(str(user_id))
        if not stored:
            self._send_visual(
                chat_id, no_subscription_text(), client_keyboard(), "subscription"
            )
            return
        info = {
            "expires_on": stored.get("expires_on") or "",
            "days_left": int(stored.get("days_left") or 0),
            "plan": stored.get("plan") or "",
            "issued_at": int(stored.get("issued_at") or 0),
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
                    main_keyboard(self.support_url),
                )
                self._licenses.pop(str(user_id), None)
                return
            logger.info("не удалось перепроверить подписку: %s", exc)
        else:
            info = {
                "expires_on": str(live.get("expires_on") or info["expires_on"]),
                "days_left": int(live.get("days_left") or info["days_left"]),
                "plan": str(live.get("plan") or info["plan"]),
                "issued_at": int(live.get("issued_at") or info["issued_at"]),
            }
            device = str(live.get("device") or device)
        self._send_license(
            chat_id,
            str(stored.get("token") or ""),
            info,
            device,
            user_id,
        )

    # -------------------------------------------------------------- cabinet

    def on_cabinet(self, chat_id: int, user_id: int) -> None:
        stored = self._licenses.get(str(user_id)) or {}
        self._send_visual(
            chat_id,
            cabinet_text(
                days_left=int(stored.get("days_left") or 0),
                expires_on=str(stored.get("expires_on") or ""),
                payments_count=self.store.paid_count_for_user(user_id),
                referrals=self.store.referrals_count(user_id),
                promo=self.store.get_user_promo(user_id),
                referral_link_value=self._referral_link(user_id),
                support_url=self.support_url,
            ),
            cabinet_keyboard(self._site_link(user_id)),
            "subscription",
        )

    def on_history(self, chat_id: int, user_id: int) -> None:
        rows = self.store.recent_for_user(user_id, 10)
        self._send(
            chat_id,
            payment_history_text(rows),
            history_keyboard(),
        )

    def on_referral(self, chat_id: int, user_id: int) -> None:
        self._send_visual(
            chat_id,
            referral_text(
                self.store.referrals_count(user_id),
                self._referral_link(user_id),
                self._get_bot_username(),
            ),
            referral_keyboard(self._referral_link(user_id)),
            "support",
        )

    # --------------------------------------------------------------- admin

    def _finish_admin_issue(
        self, chat_id: int, step: dict[str, str], target_id: int
    ) -> None:
        plan_id = str(step.get("plan") or "")
        device = str(step.get("device") or DEVICE_ANDROID)
        if device not in (DEVICE_ANDROID, DEVICE_IOS):
            device = DEVICE_ANDROID
        self.refresh_plans()
        if self.plan(plan_id) is None:
            self._send(chat_id, "Тариф не найден.", admin_keyboard())
            return
        try:
            info = self.worker.issue(plan_id, device)
        except WorkerError as exc:
            self._send(chat_id, f"Воркер отказал: {safe_text(exc)}", admin_keyboard())
            return
        token = _token_from(info)
        if not token:
            self._send(chat_id, "Воркер вернул ответ без лицензии.", admin_keyboard())
            return
        self._send_license(target_id, token, info, device, target_id)
        if target_id != chat_id:
            self._send(
                chat_id,
                f"Готово: <code>{html.escape(plan_id)}</code> / {device_title(device)} → "
                f"<code>{int(target_id)}</code>.",
                admin_keyboard(),
            )
        logger.info("админ выдал лицензию: %s/%s для %s", plan_id, device, target_id)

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
                status = f"воркер не отвечает: {safe_text(exc)}"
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
        if command == "backup":
            self._admin_backup(chat_id)
            return
        if command == "promo":
            self._admin_promo(chat_id, parts[1:])
            return
        if command == "broadcast":
            message = text.split(None, 2)
            if len(message) < 3:
                self._awaiting_broadcast.add(user_id)
                self._send(chat_id, "Пришлите следующим сообщением текст рассылки.")
            else:
                self._broadcast(chat_id, message[2])
            return
        if command == "revoke":
            if len(parts) < 3:
                self._awaiting_revoke.add(user_id)
                self._send(chat_id, "Пришлите токен SVS1… или Telegram ID для отзыва.")
            else:
                self._admin_revoke(chat_id, parts[2])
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

        if data == "sub:check":
            if self._is_subscribed(user_id):
                self._send_visual(
                    chat_id,
                    "✅ Подписка подтверждена.\n\n" + self._menu_text(user_id),
                    main_keyboard(self.support_url),
                    "welcome",
                )
            else:
                self._send_visual(
                    chat_id,
                    subscribe_text(),
                    subscribe_keyboard(self.required_channel_id),
                    "welcome",
                )
            return

        if data == "menu":
            self._send_visual(
                chat_id,
                self._menu_text(user_id),
                main_keyboard(self.support_url),
                "welcome",
            )
            return
        if data == "downloads":
            self._send_visual(
                chat_id,
                downloads_text(self.download_links, self.support_url),
                download_keyboard(self.download_links),
                "welcome",
            )
            return
        if data.startswith("wl:"):
            stored = self._licenses.get(str(user_id)) or {}
            if not str(stored.get("token") or ""):
                self._send(
                    chat_id,
                    "Сначала оформите подписку — тогда ссылка INCY обновится под оператора.",
                    main_keyboard(self.support_url),
                )
                return
            stored["operator"] = normalize_plmn(data.split(":", 1)[1])
            self._licenses[str(user_id)] = stored
            self._save_licenses()
            self.on_my_subscription(chat_id, user_id)
            return

        if data == "mine":
            self.on_my_subscription(chat_id, user_id)
            return
        if data == "cabinet":
            self.on_cabinet(chat_id, user_id)
            return
        if data == "history":
            self.on_history(chat_id, user_id)
            return
        if data == "referral":
            self.on_referral(chat_id, user_id)
            return
        if data == "promo:input":
            self._awaiting_promo.add(user_id)
            self._send(chat_id, "Пришлите промокод сообщением (3–24 буквы или цифры).")
            return

        if data.startswith("faq:"):
            key = data.split(":", 1)[1]
            self._send_visual(
                chat_id,
                faq_text(key, self.support_url),
                faq_keyboard(key, self.support_url),
                "support",
            )
            return

        if data.startswith("legal:"):
            key = data.split(":", 1)[1]
            if key == "list":
                self._send(
                    chat_id,
                    "Выберите документ из списка:",
                    legal_keyboard(),
                )
                return
            doc = LEGAL_DOCS.get(key)
            if not doc:
                self._send(
                    chat_id,
                    "Документ не найден, откройте меню заново.",
                    main_keyboard(self.support_url),
                )
                return
            self._send_visual(
                chat_id,
                doc,
                legal_keyboard(),
                "support",
            )
            return

        if data.startswith("admin:issue"):
            self._claim_admin(user_id)
            if not self._is_admin(user_id):
                self._send(chat_id, "Команда доступна только администратору.")
                return
            parts = data.split(":")
            if len(parts) == 2:
                self._send(chat_id, "Выберите тариф:", admin_issue_keyboard(self.plans))
            elif len(parts) == 3 and self.plan(parts[2]) is not None:
                self._send(
                    chat_id,
                    f"Тариф <code>{html.escape(parts[2])}</code>. Выберите устройство:",
                    admin_issue_keyboard(self.plans, device=parts[2]),
                )
            elif len(parts) == 4 and self.plan(parts[2]) is not None:
                device = parts[3] if parts[3] in (DEVICE_ANDROID, DEVICE_IOS) else DEVICE_ANDROID
                self._awaiting_issue[user_id] = {"plan": parts[2], "device": device}
                self._send(
                    chat_id,
                    "Пришлите Telegram ID получателя (или свой, чтобы получить лицензию).",
                )
            else:
                self._send(chat_id, admin_help_text(self.plans), admin_keyboard())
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
            elif action == "backup":
                self._admin_backup(chat_id)
            elif action == "revoke":
                self._awaiting_revoke.add(user_id)
                self._send(chat_id, "Пришлите токен SVS1… или Telegram ID для отзыва.")
            elif action == "ping":
                try:
                    self.worker.plans()
                    status = "воркер отвечает"
                except WorkerError as exc:
                    status = f"воркер не отвечает: {safe_text(exc)}"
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
            self._send_visual(
                chat_id,
                incy_caveat() + f"\n\nКлиент: {self.incy_url}",
                main_keyboard(self.support_url),
                "iphone",
            )
            return

        plan_pick = parse_plan_callback(data)
        if plan_pick is not None:
            self.on_plan(chat_id, *plan_pick, user_id=user_id)
            return

        parsed = parse_callback(data)
        if parsed is None:
            self._send(chat_id, "Кнопка устарела, откройте меню заново.", main_keyboard(self.support_url))
            return
        action, value = parsed

        if action == "trial" and value == "pick":
            self._send_visual(
                chat_id,
                f"Пробный период на {self.trial_days} дня.\n"
                "Выберите устройство:",
                device_keyboard("trial"),
                "plans",
            )
            return
        if action == "trial" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self.on_trial(chat_id, user_id, value)
            return
        if action == "buy" and value == "pick":
            self._send_visual(
                chat_id, "Выберите устройство:", device_keyboard("buy"), "plans"
            )
            return
        if action == "buy" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self.refresh_plans()
            self._send_visual(
                chat_id,
                f"<b>{device_title(value)}</b>\n\nВыберите тариф. "
                "СБП, криптовалюта, звёзды Telegram и карта — на ваш выбор.",
                plans_keyboard(value, self.plans, self.support_url),
                "plans",
            )
            return
        if action == "help" and value == "pick":
            self._send_visual(
                chat_id, "Выберите устройство:", device_keyboard("help"), "support"
            )
            return
        if action == "help" and value in (DEVICE_ANDROID, DEVICE_IOS):
            self._send_visual(
                chat_id,
                help_text(value, self.happ_url, self.incy_url, self.support_url),
                client_keyboard() if value == DEVICE_ANDROID else main_keyboard(self.support_url),
                "android" if value == DEVICE_ANDROID else "iphone",
            )
            return

        self._send_visual(
            chat_id, self._menu_text(user_id), main_keyboard(self.support_url), "welcome"
        )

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
                    "Подписка стоит от 59 ₽ в месяц.",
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
        try:
            self._auto_backup(force=True)
        except Exception:
            logger.warning("не удалось выполнить автобэкап")

    # ------------------------------------------------------------------- plan

    def on_plan(self, chat_id: int, plan_id: str, device: str, user_id: int = 0) -> None:
        self.refresh_plans()
        plan, promo, bonus_days = self._effective_plan(plan_id, user_id)
        if plan is None:
            self._send_visual(
                chat_id, "Тариф не найден, откройте меню заново.",
                main_keyboard(self.support_url), "plans",
            )
            return
        note = f"\nПромокод <code>{html.escape(promo)}</code> применён." if promo else ""
        if bonus_days:
            note += f"\nБонус: +{bonus_days} дн. к подписке после оплаты."
        self._send_visual(
            chat_id,
            f"<b>{plan['title']}</b> — {plan['price_rub']} ₽ / "
            f"{int(plan.get('price_stars') or 0)} ⭐{note}\n\n"
            "Данные карты видит только платёжный провайдер — бот их не "
            "сохраняет. Напомним за 3 дня до окончания доступа.\n\n"
            "Выберите способ оплаты:",
            payment_method_keyboard(plan_id, device),
            "payment",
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
        parsed = parse_payment_payload_with_invoice(
            str(payment.get("invoice_payload") or "")
        )
        if parsed is None:
            # Старые invoice всё ещё parses старым форматом (4/5 полей).
            payload = parse_payment_payload_ex(
                str(payment.get("invoice_payload") or "")
            )
            if payload is None:
                parsed = None
            else:
                plan_id, device, buyer_id, promo = payload
                parsed = (plan_id, device, buyer_id, promo, "")
        if not parsed or not chat_id:
            logger.warning("платёж без валидного payload: %s", charge_id)
            return
        if not self._mark_processed(charge_id):
            logger.info("платёж %s уже обработан", charge_id)
            return

        plan_id, device, buyer_id, promo, invoice_id = parsed
        if invoice_id:
            # Invoice привязан к конкретной строке: чужие/устаревшие invoice
            # больше не могут выдать лицензию без проверки суммы.
            row = self.store.find_by_external("stars", invoice_id)
            if row is None or (
                int(row["chat_id"]) != chat_id
                or str(row["plan_id"]) != plan_id
                or str(row["device"]) != device
            ):
                logger.warning("Stars-платёж %s: invoice не найден или чужой", charge_id)
                return
        else:
            # Legacy-путь для invoice, выставленных до обновления бота.
            row = self.store.find_pending_stars(chat_id, plan_id)
        plan, code, bonus_days = self._effective_plan(plan_id, buyer_id, promo)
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
        if invoice_id and row is not None:
            stored = int(row["amount"] or 0)
            if stored and actual != stored:
                logger.warning("Stars-платёж %s: сумма не совпала с invoice", charge_id)
                return
        if row is not None:
            self.store.set_external(int(row["id"]), charge_id)
            self.store.mark_paid(int(row["id"]), charge_id)
            self.store.log(int(row["id"]), "paid", charge_id)
        if charge_id in self._pending:
            return
        if code and self.store.use_promo(code, buyer_id, int(row["id"]) if row else 0):
            self.store.clear_user_promo(buyer_id)
        extra_days = bonus_days + self.store.take_referral_bonus(buyer_id)
        self._queue_payment(
            charge_id,
            plan_id,
            device,
            chat_id,
            buyer_id,
            promo=code,
            extra_days=extra_days,
            provider="stars",
            external_id=charge_id,
        )
        self._pending[charge_id]["amount"] = str(payment.get("total_amount") or "")
        self._save_pending()
        self._credit_referrer(buyer_id)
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
        try:
            issued_at = int(info.get("issued_at") or 0)
            issued_on = (
                datetime.fromtimestamp(issued_at).strftime("%d.%m.%Y") if issued_at > 0 else ""
            )
        except (TypeError, ValueError, OSError):
            issued_on = ""
        plmn = str((self._licenses.get(str(user_id)) or {}).get("operator") or "")
        text = license_text(
            device=device,
            token=token,
            base_url=self.public_base_url,
            expires_on=str(info.get("expires_on") or ""),
            days_left=int(info.get("days_left") or 0),
            happ_url=self.happ_url,
            incy_url=self.incy_url,
            plan=str(info.get("plan") or ""),
            issued_on=issued_on,
            operator_plmn=plmn,
            expires_unix=int(info.get("expires_unix") or info.get("exp") or 0),
        )
        keyboard = license_keyboard(device, int(info.get("days_left") or 0), plmn)
        # Полный текст со ссылкой активации доставляется даже если фото не ушло.
        self._send_visual(
            chat_id, text, keyboard, "android" if device == DEVICE_ANDROID else "iphone"
        )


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
    base_url = (
        os.getenv("WORKER_BASE_URL")
        or os.getenv("PUBLIC_BASE_URL")
        or "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
    ).strip().rstrip("/")
    site_url = (
        os.getenv("BOT_SITE_URL")
        or os.getenv("PUBLIC_BASE_URL")
        or "https://taskovpn-sub.pages.dev"
    ).strip().rstrip("/")
    subscription_base = (
        os.getenv("SUBSCRIPTION_BASE_URL")
        or os.getenv("PUBLIC_BASE_URL")
        or "https://taskovpn-sub.pages.dev"
    ).strip().rstrip("/")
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
        "platega_merchant_id": os.getenv("PLATEGA_MERCHANT_ID", ""),
        "platega_secret": os.getenv("PLATEGA_SECRET", ""),
        "platega_api_url": os.getenv("PLATEGA_API_URL", "https://api.payplatform.cc"),
        "platega_return_url": os.getenv("PLATEGA_RETURN_URL", site_url),
        "platega_failed_url": os.getenv("PLATEGA_FAILED_URL", site_url),
    }
    platega_ready = all(
        str(webhook_config.get(key) or "").strip()
        for key in ("platega_merchant_id", "platega_secret")
    )
    logger.info(
        "Platega: %s",
        " боевые ключи загружены, карты доступны" if platega_ready else " ожидает боевые ключи — карты недоступны",
    )
    download_links = {
        "android_apk": os.getenv("APK_URL", f"{base_url}/download").strip(),
        "ios_incy": os.getenv("INCY_URL", "https://incy.app").strip(),
    }
    return BillingBot(
        token=token,
        worker=WorkerClient(
            base_url,
            admin_token=admin_token,
            bot_token=token,
            fallback_base_urls=WORKER_FALLBACK_URLS,
        ),
        download_links=download_links,
        public_base_url=site_url,
        apk_path=_apk_path_from_env(),
        happ_url="",
        incy_url=os.getenv("INCY_URL", "https://incy.app"),
        support_url=os.getenv("SUPPORT_URL", "https://t.me/SKPbITb"),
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
        required_channel_id=os.getenv("REQUIRED_CHANNEL_ID", "").strip(),
        data_dir=data_dir,
        backup_chat_id=int(
            os.getenv("BACKUP_CHAT_ID", "") or os.getenv("ADMIN_TELEGRAM_ID", "0") or 0
        ),
        backup_gist_id=os.getenv("BACKUP_GIST_ID", "").strip(),
        backup_gist_token=os.getenv("BACKUP_GIST_TOKEN", "").strip(),
        backup_interval_hours=(
            _env_int("BACKUP_INTERVAL_HOURS", 0) / 1.0
            if os.getenv("BACKUP_INTERVAL_HOURS", "").strip()
            else _env_int("BACKUP_INTERVAL_MINUTES", 30) / 60.0
        ),
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    build_bot_from_env().run()
