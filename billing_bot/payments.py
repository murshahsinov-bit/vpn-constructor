# -*- coding: utf-8 -*-
"""Платёжные провайдеры TASKO VPN.

Четыре provider-а за одним интерфейсом:

* StarsProvider   — Telegram Stars (XTR), без внешнего эквайринга;
* SBPProvider     — СБП/карты через YooKassa;
* CryptoProvider  — TON/USDT через Crypto Pay (@CryptoBot);
* WataProvider    — карты через WATA H2H (ссылка /links + вебхук RSA-SHA512);
* WataSbpProvider — нативный СБП WATA (/payments/sbp), статус по /v2/transactions.

Всё на стандартной библиотеке: бот работает одним процессом на тарифе Free
хосте, без aiogram/FastAPI и без отдельной БД-службы. `sqlite3` даёт
атомарную идемпотентность (UNIQUE(provider, external_id)), а вебхуки
дополнительно перепроверяются запросом к API провайдера — подделать оплату
нельзя даже если злоумышленник знает номер счёта.

Настроенный вебхук необязателен: те же статусы опрашиваются из цикла бота,
а кнопка «Проверить оплату» работает сразу после оплаты.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import sqlite3
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, Callable

logger = logging.getLogger("shieldvpn.payments")

try:
    from .logging_safety import safe_webhook_path
except ImportError:  # запуск как скрипт
    from logging_safety import safe_webhook_path  # type: ignore[no-redef]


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
    raw_status: str = ""  # refunded distinguisher for canceled events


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


#: Имя небольшого JSON с Telegram file_id (ключ — sha256 файла).
FILE_ID_CACHE_NAME = "file_ids.json"
#: Чтобы JSON не рос бесконечно, храним только последние хеши файлов.
MAX_FILE_IDS = 64
#: Имя бинарного бэкапа в Gist: GitHub хранит текст, поэтому tar.gz в base64.
GIST_BACKUP_FILE = "taskovpn_autobackup.tar.gz.b64"
#: Указатель на последний #autobackup в Telegram: нужен, если Gist-архив недоступен.
GIST_META_FILE = "taskovpn_autobackup_meta.json"
GIST_API_URL = "https://api.github.com"
_DB_SUFFIXES = (".sqlite3", ".sqlite", ".db")


class FileIdCache:
    """Кэш Telegram file_id по sha256 содержимого файла (без секретов)."""

    def __init__(self, path: Path | str | None) -> None:
        self.path = Path(path) if path else None
        self._items: dict[str, str] = {}
        if self.path is not None and self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return
            if isinstance(data, dict):
                self._items = {
                    str(key): str(value)
                    for key, value in data.items()
                    if str(key) and str(value)
                }

    def get(self, digest: str) -> str:
        return self._items.get(str(digest), "")

    def set(self, digest: str, file_id: str) -> None:
        if not digest or not file_id:
            return
        self._items[str(digest)] = str(file_id)
        while len(self._items) > MAX_FILE_IDS:
            self._items.pop(next(iter(self._items)))
        self._save()

    def remove(self, digest: str) -> None:
        if self._items.pop(str(digest), None) is not None:
            self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(
                json.dumps(self._items, sort_keys=True, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        except OSError as exc:
            # Путь/тип ошибки в логи не пишем: там может быть имя секретного файла.
            logger.warning("кэш file_id не сохранён: %s", type(exc).__name__)


def data_dir_has_state(data_dir: Path | str | None) -> bool:
    """Пуст ли DATA_DIR: служебный кэш file_id состоянием не считаем."""
    if not data_dir:
        return False
    root = Path(data_dir)
    if not root.is_dir():
        return False
    try:
        for item in root.iterdir():
            if item.is_file() and item.name not in (
                FILE_ID_CACHE_NAME,
                FILE_ID_CACHE_NAME + ".tmp",
            ):
                return True
            if item.is_dir() and not item.name.startswith("."):
                return True
    except OSError:
        return False
    return False


def archive_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


#: Архивы DATA_DIR шифруются симметрично до отправки в Telegram/Gist.
BACKUP_ENC_MAGIC = b"TASKOVPNENC1\n"
BACKUP_ENC_EXT = ".tar.gz.enc"
_BACKUP_SALT_SIZE = 16
_BACKUP_NONCE_SIZE = 16
_BACKUP_TAG_SIZE = 32


def _backup_keys(secret: str, salt: bytes) -> tuple[bytes, bytes]:
    material = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt, 200_000, dklen=64
    )
    return material[:32], material[32:]


def _xor_stream(key: bytes, nonce: bytes, size: int) -> bytes:
    """Deterministic keystream from HMAC-SHA256 (stdlib-only, no extra deps)."""
    out = bytearray()
    counter = 0
    while len(out) < size:
        out.extend(
            hmac.new(
                key, nonce + counter.to_bytes(4, "big"), hashlib.sha256
            ).digest()
        )
        counter += 1
    return bytes(out[:size])


def is_encrypted_archive(blob: bytes) -> bool:
    return blob.startswith(BACKUP_ENC_MAGIC)


def encrypt_archive(blob: bytes, secret: str) -> bytes:
    """Шифрует tar.gz: magic + salt + nonce + ciphertext + HMAC-SHA256."""
    if not secret:
        raise ValueError("ключ шифрования бэкапа пуст")
    salt = os.urandom(_BACKUP_SALT_SIZE)
    nonce = os.urandom(_BACKUP_NONCE_SIZE)
    enc_key, mac_key = _backup_keys(secret, salt)
    stream = _xor_stream(enc_key, nonce, len(blob))
    ciphertext = bytes(left ^ right for left, right in zip(blob, stream))
    body = BACKUP_ENC_MAGIC + salt + nonce + ciphertext
    tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    return body + tag


def decrypt_archive(blob: bytes, secret: str) -> bytes:
    """Расшифровывает бэкап; старые plaintext gzip-архивы принимаются как есть."""
    if not blob.startswith(BACKUP_ENC_MAGIC):
        if blob[:2] == b"\x1f\x8b":
            return blob  # обратная совместимость с plaintext-бэкапами
        raise RuntimeError("неизвестный формат архива")
    if not secret:
        raise ValueError("ключ шифрования бэкапа пуст")
    start = len(BACKUP_ENC_MAGIC)
    salt = blob[start : start + _BACKUP_SALT_SIZE]
    nonce = blob[start + _BACKUP_SALT_SIZE : start + _BACKUP_SALT_SIZE + _BACKUP_NONCE_SIZE]
    ciphertext = blob[start + _BACKUP_SALT_SIZE + _BACKUP_NONCE_SIZE : -_BACKUP_TAG_SIZE]
    tag = blob[-_BACKUP_TAG_SIZE:]
    if len(salt) != _BACKUP_SALT_SIZE or len(nonce) != _BACKUP_NONCE_SIZE or not ciphertext:
        raise RuntimeError("архив бэкапа повреждён")
    enc_key, mac_key = _backup_keys(secret, salt)
    expected = hmac.new(mac_key, blob[:-_BACKUP_TAG_SIZE], hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise RuntimeError("архив повреждён или ключ неверен")
    stream = _xor_stream(enc_key, nonce, len(ciphertext))
    return bytes(left ^ right for left, right in zip(ciphertext, stream))


def create_data_archive(data_dir: Path | str, dest_dir: Path | str) -> Path:
    """ tar.gz всего DATA_DIR; SQLite копируется через backup() для консистентности. """
    root = Path(data_dir)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = Path(dest_dir) / f"taskovpn-data-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory(prefix="taskovpn-db-") as tmp:
        staging = Path(tmp)
        root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "w:gz") as tar:
            for item in sorted(root.rglob("*")):
                if not item.is_file() or archive in item.parents:
                    continue
                rel = item.relative_to(root)
                if item.name.lower().endswith(_DB_SUFFIXES):
                    # WAL-файл может быть не записан на диск — снимаем консистентную копию.
                    copy = staging / str(rel).replace("\\", "_").replace("/", "_")
                    source: sqlite3.Connection | None = None
                    target: sqlite3.Connection | None = None
                    try:
                        source = sqlite3.connect(f"file:{item.as_posix()}?mode=ro", uri=True)
                        target = sqlite3.connect(str(copy))
                        source.backup(target)
                        tar.add(copy, arcname=str(rel))
                        continue
                    except sqlite3.Error:
                        pass  # битая/не sqlite-база уходит в архив как обычный файл
                    finally:
                        if target is not None:
                            target.close()
                        if source is not None:
                            source.close()
                tar.add(item, arcname=str(rel))
    return archive


def extract_data_archive(blob: bytes, data_dir: Path | str) -> int:
    """Безопасная распаковка бэкапа в DATA_DIR; возвращает число файлов."""
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    extracted = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        safe_members = []
        for member in tar.getmembers():
            name = str(member.name or "").lstrip("/")
            target = (root / name).resolve()
            if target != root.resolve() and not str(target).startswith(str(root.resolve()) + os.sep):
                raise RuntimeError("архив содержит путь вне DATA_DIR")
            if member.isfile() or member.isdir():
                safe_members.append(member)
        try:
            tar.extractall(path=root, members=safe_members, filter="data")
        except TypeError:  # старые версии Python без filter=
            tar.extractall(path=root, members=safe_members)
        extracted = sum(1 for member in safe_members if member.isfile())
    return extracted


class GistBackup:
    """Опциональный бэкап DATA_DIR в Gist; только stdlib, токен не логируется."""

    def __init__(self, gist_id: str = "", token: str = "", filename: str = "") -> None:
        self.gist_id = str(gist_id or "").strip()
        self.token = str(token or "").strip()
        self.filename = str(filename or GIST_BACKUP_FILE).strip() or GIST_BACKUP_FILE

    @property
    def configured(self) -> bool:
        return bool(self.gist_id and self.token)

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Authorization": f"Bearer {self.token}",
        }
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"{GIST_API_URL}{path}", data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Gist HTTP {exc.code}") from exc
        except Exception as exc:
            # В исключении может быть URL с токеном — наружу только тип.
            raise RuntimeError(f"Gist {type(exc).__name__}") from exc

    def _load(self) -> dict[str, Any]:
        if not self.configured:
            return {}
        return self._request("GET", f"/gists/{urllib.parse.quote(self.gist_id, safe='')}")

    def _file_content(self, payload: dict[str, Any], filename: str) -> str:
        item = (payload.get("files") or {}).get(filename) or {}
        content = str(item.get("content") or "")
        if item.get("truncated") and item.get("raw_url"):
            request = urllib.request.Request(
                str(item["raw_url"]),
                headers={
                    "Accept": "application/vnd.github.raw+json",
                    "Authorization": f"Bearer {self.token}",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    content = response.read().decode("utf-8")
            except Exception as exc:
                raise RuntimeError(f"Gist raw {type(exc).__name__}") from exc
        return content

    def download(self) -> bytes | None:
        content = self._file_content(self._load(), self.filename)
        if not content:
            return None
        try:
            return base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RuntimeError("Gist: некорректный base64 архива") from exc

    def download_meta(self) -> dict[str, Any]:
        """Небольшой JSON с Telegram file_id последнего бэкапа."""
        content = self._file_content(self._load(), GIST_META_FILE)
        if not content:
            return {}
        try:
            value = json.loads(content)
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) else {}

    def upload(self, blob: bytes, telegram_file_id: str = "") -> None:
        if not self.configured:
            return
        encoded = base64.b64encode(blob).decode("ascii")
        meta = json.dumps(
            {"telegram_file_id": str(telegram_file_id or ""), "at": int(time.time())},
            ensure_ascii=False,
        )
        self._request(
            "PATCH",
            f"/gists/{urllib.parse.quote(self.gist_id, safe='')}",
            {
                "files": {
                    self.filename: {"content": encoded},
                    GIST_META_FILE: {"content": meta},
                }
            },
        )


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
        # Миграция: токен выданной лицензии нужен, чтобы отозвать её при refund.
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(payments)")}
        if "license_token" not in columns:
            self.conn.execute(
                "ALTER TABLE payments ADD COLUMN license_token TEXT NOT NULL DEFAULT ''"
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
        # «Франкенштейн»: промокоды, рефералы и служебные настройки живут
        # в той же SQLite-базе, что и платежи — без отдельной БД и зависимостей.
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promos (
                code TEXT PRIMARY KEY,
                percent INTEGER NOT NULL,
                bonus_days INTEGER NOT NULL DEFAULT 0,
                max_uses INTEGER NOT NULL DEFAULT 0,
                used INTEGER NOT NULL DEFAULT 0,
                expires_at INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_uses (
                code TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                payment_id INTEGER NOT NULL DEFAULT 0,
                used_at INTEGER NOT NULL,
                PRIMARY KEY (code, user_id)
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_promos (
                user_id INTEGER PRIMARY KEY,
                code TEXT NOT NULL,
                applied_at INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS referrals (
                user_id INTEGER PRIMARY KEY,
                referrer_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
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

    def set_license_token(self, row_id: int, token: str) -> None:
        self.conn.execute(
            "UPDATE payments SET license_token=?, updated_at=? WHERE id=?",
            (str(token or ""), int(time.time()), int(row_id)),
        )
        self.conn.commit()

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

    def pending_stars(self, limit: int = 50, older_than: int = 0) -> list[sqlite3.Row]:
        """Неподтверждённые Stars-инвойсы для ручной сверки с кабинетом бота."""
        cutoff = int(time.time()) - max(0, int(older_than))
        return self.conn.execute(
            """SELECT * FROM payments WHERE status='pending' AND provider='stars'
               AND updated_at<=? ORDER BY id LIMIT ?""",
            (cutoff, int(limit)),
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

    def remove_admin(self, telegram_id: int) -> None:
        self.conn.execute("DELETE FROM admins WHERE telegram_id=?", (int(telegram_id),))
        self.conn.commit()

    # ------------------------------------------------------------- promo codes

    def add_promo(
        self, code: str, percent: int, bonus_days: int = 0, max_uses: int = 0
    ) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO promos
               (code, percent, bonus_days, max_uses, used, expires_at, active, created_at)
               VALUES (?, ?, ?, ?, 0, 0, 1, ?)""",
            (
                str(code).strip().upper(),
                int(percent),
                int(bonus_days),
                int(max_uses),
                int(time.time()),
            ),
        )
        self.conn.commit()

    def list_promos(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM promos ORDER BY created_at DESC LIMIT ?", (int(limit),)
        ).fetchall()

    def get_promo(self, code: str, user_id: int = 0) -> sqlite3.Row | None:
        normalized = str(code).strip().upper()
        if not normalized:
            return None
        row = self.conn.execute(
            "SELECT * FROM promos WHERE code=? AND active=1", (normalized,)
        ).fetchone()
        if row is None:
            return None
        if int(row["expires_at"] or 0) and int(row["expires_at"]) < int(time.time()):
            return None
        if int(row["max_uses"] or 0) and int(row["used"] or 0) >= int(row["max_uses"]):
            return None
        if user_id and self.conn.execute(
            "SELECT 1 FROM promo_uses WHERE code=? AND user_id=?",
            (normalized, int(user_id)),
        ).fetchone():
            return None
        return row

    def disable_promo(self, code: str) -> bool:
        cursor = self.conn.execute(
            "UPDATE promos SET active=0 WHERE code=?", (str(code).strip().upper(),)
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def delete_promo(self, code: str) -> bool:
        normalized = str(code).strip().upper()
        cursor = self.conn.execute("DELETE FROM promos WHERE code=?", (normalized,))
        self.conn.execute("DELETE FROM promo_uses WHERE code=?", (normalized,))
        self.conn.execute("DELETE FROM user_promos WHERE code=?", (normalized,))
        self.conn.commit()
        return cursor.rowcount > 0

    def use_promo(self, code: str, user_id: int, payment_id: int = 0) -> bool:
        """Списывает одно применение; повтор для того же пользователя — no-op."""
        normalized = str(code).strip().upper()
        if not normalized:
            return False
        cursor = self.conn.execute(
            """INSERT OR IGNORE INTO promo_uses(code, user_id, payment_id, used_at)
               VALUES (?, ?, ?, ?)""",
            (normalized, int(user_id), int(payment_id), int(time.time())),
        )
        if not cursor.rowcount:
            return False
        self.conn.execute("UPDATE promos SET used=used+1 WHERE code=?", (normalized,))
        self.conn.execute(
            """UPDATE promos SET active=0
               WHERE code=? AND max_uses>0 AND used>=max_uses""",
            (normalized,),
        )
        self.conn.commit()
        return True

    def set_user_promo(self, user_id: int, code: str) -> None:
        self.conn.execute(
            """INSERT INTO user_promos(user_id, code, applied_at) VALUES (?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET code=excluded.code,
               applied_at=excluded.applied_at""",
            (int(user_id), str(code).strip().upper(), int(time.time())),
        )
        self.conn.commit()

    def get_user_promo(self, user_id: int) -> str:
        row = self.conn.execute(
            "SELECT code FROM user_promos WHERE user_id=?", (int(user_id),)
        ).fetchone()
        return str(row["code"]) if row else ""

    def clear_user_promo(self, user_id: int) -> None:
        self.conn.execute("DELETE FROM user_promos WHERE user_id=?", (int(user_id),))
        self.conn.commit()

    # --------------------------------------------------------------- referrals

    def add_referral(self, user_id: int, referrer_id: int) -> bool:
        if not user_id or not referrer_id or int(user_id) == int(referrer_id):
            return False
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO referrals(user_id, referrer_id, created_at) VALUES (?, ?, ?)",
            (int(user_id), int(referrer_id), int(time.time())),
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def referrals_count(self, referrer_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM referrals WHERE referrer_id=?", (int(referrer_id),)
        ).fetchone()
        return int(row["n"]) if row else 0

    def referred_by(self, user_id: int) -> int:
        row = self.conn.execute(
            "SELECT referrer_id FROM referrals WHERE user_id=?", (int(user_id),)
        ).fetchone()
        return int(row["referrer_id"]) if row else 0

    def add_referral_bonus(self, referrer_id: int, days: int) -> None:
        if not referrer_id or days <= 0:
            return
        key = f"refbonus:{int(referrer_id)}"
        current = self.bounded_referral_bonus(referrer_id)
        self.set_setting(key, str(min(365, current + int(days))))

    def bounded_referral_bonus(self, referrer_id: int) -> int:
        try:
            return max(0, min(365, int(self.get_setting(f"refbonus:{int(referrer_id)}", "0"))))
        except (TypeError, ValueError):
            return 0

    def take_referral_bonus(self, referrer_id: int) -> int:
        """Списываем накопленные дни один раз — при выдаче следующей лицензии."""
        days = self.bounded_referral_bonus(referrer_id)
        if days:
            self.set_setting(f"refbonus:{int(referrer_id)}", "0")
        return days

    # ------------------------------------------------------------ user report

    def recent_for_user(self, user_id: int, limit: int = 5) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT * FROM payments WHERE user_id=?
               ORDER BY id DESC LIMIT ?""",
            (int(user_id), int(limit)),
        ).fetchall()

    def paid_count_for_user(self, user_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM payments WHERE user_id=? AND status='paid'",
            (int(user_id),),
        ).fetchone()
        return int(row["n"]) if row else 0

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(key), str(value)),
        )
        self.conn.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key=?", (str(key),)
        ).fetchone()
        return str(row["value"]) if row else default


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
        promo: str = "",
    ) -> PaymentResult:
        raise NotImplementedError

    def check_status(self, external_id: str) -> str:
        return "pending"

    def status_details(self, external_id: str) -> tuple[str, str]:
        """Статус и его «сырое» значение провайдера (нужно для refund)."""
        return self.check_status(external_id), ""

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

    def create_payment(self, plan, device, chat_id, user_id, promo="") -> PaymentResult:
        try:
            from .core import device_title, payment_payload
        except ImportError:  # запуск как скрипт
            from core import device_title, payment_payload  # type: ignore[no-redef]

        stars = int(plan.get("price_stars") or 1)
        external_id = f"invoice-{chat_id}-{plan['id']}-{int(time.time() * 1000)}"
        payload = payment_payload(str(plan["id"]), device, chat_id, promo, external_id)
        result = self.store.create(
            self.name,
            external_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            str(stars),
            "XTR",
            payload=payload,
        )
        self.send_invoice(
            {
                "chat_id": chat_id,
                "title": f"TASKO VPN — {plan['title']}",
                "description": (
                    f"Доступ на {plan['days']} дней для {device_title(device)}. "
                    "Обход DPI для YouTube и автовыбор серверов."
                ),
                "payload": payload,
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

    def create_payment(self, plan, device, chat_id, user_id, promo="") -> PaymentResult:
        price = int(plan.get("price_rub") or 0)
        key = hashlib.sha256(
            f"sbp|{plan['id']}|{device}|{int(user_id)}|{price}|{promo}|"
            f"{int(time.time() // 86400)}".encode()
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
                "description": f"TASKO VPN — {plan['title']}",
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
            payload=str(promo or ""),
        )
        self.store.log(result.row_id, "created", payment_id)
        return PaymentResult(result.row_id, payment_id, url, str(price), "RUB", result.duplicate)

    def status_details(self, external_id: str) -> tuple[str, str]:
        try:
            response = _json_request(
                f"{self.api_url}/payments/{urllib.parse.quote(external_id, safe='')}",
                headers=self._headers(),
            )
        except RuntimeError as exc:
            logger.warning("YooKassa status %s: %s", external_id, exc)
            return "pending", ""
        status = str(response.get("status") or "")
        if status == "succeeded":
            return "paid", status
        if status in ("canceled", "refunded"):
            return "canceled", status
        return "pending", status

    def check_status(self, external_id: str) -> str:
        return self.status_details(external_id)[0]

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
        status, raw_status = self.status_details(payment_id)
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
        return WebhookEvent(payment_id, status, amount, "RUB", raw_status=raw_status)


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

    def create_payment(self, plan, device, chat_id, user_id, promo="") -> PaymentResult:
        try:
            from .core import payment_payload
        except ImportError:  # запуск как скрипт
            from core import payment_payload  # type: ignore[no-redef]

        amount = self._rub_to_asset(int(plan.get("price_rub") or 0))
        payload = payment_payload(str(plan["id"]), device, chat_id, promo)
        result = self._call(
            "createInvoice",
            {
                "asset": self.asset,
                "amount": amount,
                "description": f"TASKO VPN — {plan['title']}",
                "payload": payload,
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
            self.name,
            invoice_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            amount,
            self.asset,
            payload=payload,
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

    def status_details(self, external_id: str) -> tuple[str, str]:
        invoice = self._invoice(external_id)
        if not invoice:
            return "pending", ""
        raw_status = str(invoice.get("status") or "")
        status = "pending"
        if raw_status == "paid":
            status = "paid"
        elif raw_status in ("expired", "refunded"):
            status = "canceled"
        return status, raw_status

    def check_status(self, external_id: str) -> str:
        return self.status_details(external_id)[0]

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


WATA_DEFAULT_API = "https://api.wata.pro/api/h2h"
#: Актуальная документация H2H: GET транзакций не чаще одного раза в 45 секунд.
WATA_STATUS_LIMIT_SECONDS = 46
# DigestInfo для SHA-512 в EMSA-PKCS#1 v1.5 (RFC 8017).
WATA_SHA512_PREFIX = bytes.fromhex("3051300d060960864801650304020305000440")


def _der_tlv(data: bytes, offset: int = 0) -> tuple[int, bytes, int]:
    """Минимальный читатель DER: тег, значение, смещение после значения."""
    if offset + 2 > len(data):
        raise ValueError("truncated DER")
    tag = data[offset]
    length = data[offset + 1]
    start = offset + 2
    if length & 0x80:
        count = length & 0x7F
        if not count or count > 4 or start + count > len(data):
            raise ValueError("bad DER length")
        length = int.from_bytes(data[start : start + count], "big")
        start += count
    end = start + length
    if end > len(data):
        raise ValueError("truncated DER value")
    return tag, data[start:end], end


def _rsa_public_numbers(key: str) -> tuple[int, int]:
    """Достаёт (n, e) из PEM/base64 SubjectPublicKeyInfo или PKCS#1."""
    text = (key or "").strip()
    if "-----BEGIN" in text:
        body = "".join(
            line.strip() for line in text.splitlines() if not line.startswith("-----")
        )
        der = base64.b64decode(body, validate=True)
    else:
        der = base64.b64decode(text, validate=True)
    tag, top, _ = _der_tlv(der)
    if tag != 0x30:
        raise ValueError("not a DER sequence")
    tag, first, position = _der_tlv(top)
    if tag == 0x30:  # SubjectPublicKeyInfo: AlgorithmIdentifier + BIT STRING
        tag, bit_string, _ = _der_tlv(top, position)
        if tag != 0x03 or not bit_string:
            raise ValueError("bad public key bit string")
        rsa_tag, rsa_sequence, _ = _der_tlv(bit_string[1:])
    else:  # PKCS#1: сразу sequence из двух INTEGER
        rsa_tag, rsa_sequence = 0x30, top
    if rsa_tag != 0x30:
        raise ValueError("bad RSA public key")
    tag_n, modulus, position = _der_tlv(rsa_sequence)
    tag_e, exponent, _ = _der_tlv(rsa_sequence, position)
    if tag_n != 0x02 or tag_e != 0x02:
        raise ValueError("bad RSA numbers")
    modulus_int = int.from_bytes(modulus, "big")
    exponent_int = int.from_bytes(exponent, "big")
    if modulus_int <= 0 or exponent_int <= 0:
        raise ValueError("bad RSA numbers")
    return modulus_int, exponent_int


def verify_wata_signature(body: bytes, signature: str, public_key: str) -> bool:
    """WATA шлёт base64(RSA-SHA512(raw body)) в заголовке X-Signature.

    Проверка на стандартной библиотеке: бот работает без `cryptography` и
    других зависимостей. Ключ и подпись никогда не попадают в логи.
    """
    try:
        modulus, exponent = _rsa_public_numbers(public_key)
        clean = signature.strip().replace("-", "+").replace("_", "/")
        raw = base64.b64decode(clean + "=" * (-len(clean) % 4), validate=True)
        size = (modulus.bit_length() + 7) // 8
        if len(raw) != size:
            return False
        digest = hashlib.sha512(body).digest()
        padding_length = size - len(WATA_SHA512_PREFIX) - len(digest) - 3
        if padding_length < 8:
            return False
        encoded = (
            b"\x00\x01"
            + b"\xff" * padding_length
            + b"\x00"
            + WATA_SHA512_PREFIX
            + digest
        )
        return pow(int.from_bytes(raw, "big"), exponent, modulus) == int.from_bytes(
            encoded, "big"
        )
    except (ValueError, TypeError, binascii.Error):
        return False


def _amount_equal(actual: Any, expected: Any) -> bool:
    try:
        return abs(float(actual) - float(expected)) <= 0.01
    except (TypeError, ValueError):
        return False


class WataProvider(PaymentProvider):
    """Карты и СБП через WATA: платёжная ссылка + вебхук с RSA-подписью.

    WATA создаёт ссылку `POST /api/h2h/links`, а статус транзакции ищется по
    `orderId` через `GET /api/h2h/v2/transactions`. Идентификатор ссылки
    временный, поэтому внешним ID счёта у нас становится `orderId`.
    """

    name = "wata"

    def __init__(self, store: PaymentStore, config: dict[str, Any]) -> None:
        super().__init__(store, config)
        self.token = str(config.get("wata_token") or "")
        self.api_url = str(config.get("wata_api_url") or WATA_DEFAULT_API).rstrip("/")
        self.public_key = str(config.get("wata_public_key") or "")
        self.currency = str(config.get("wata_currency") or "RUB").upper()
        self.return_url = str(
            config.get("wata_success_url") or config.get("return_url") or "https://t.me/taskovpnbot"
        )
        self.fail_url = str(config.get("wata_fail_url") or self.return_url)
        self.terminal_id = str(config.get("wata_terminal_id") or "")
        self.webhook_path = str(config.get("wata_webhook_path") or "/webhook/wata")
        self._key_value = ""
        self._key_fetched_at = 0.0
        self._status_cache: dict[str, tuple[float, str]] = {}
        self._last_status_call = 0.0

    def configured(self) -> bool:
        return bool(self.token)

    def matches(self, path: str) -> bool:
        return path.rstrip("/") == self.webhook_path.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _public_key(self) -> str:
        if self.public_key:
            try:
                _rsa_public_numbers(self.public_key)
            except (ValueError, TypeError, binascii.Error) as exc:
                raise WebhookRejected("bad configured public key") from exc
            return self.public_key
        now = time.time()
        if self._key_value and now - self._key_fetched_at < 3600:
            return self._key_value
        try:
            response = _json_request(
                f"{self.api_url}/public-key", headers={"Content-Type": "application/json"}
            )
        except RuntimeError as exc:
            raise WebhookRejected("public key unavailable") from exc
        value = str(response.get("value") or "") if isinstance(response, dict) else ""
        try:
            _rsa_public_numbers(value)
        except (ValueError, TypeError, binascii.Error) as exc:
            raise WebhookRejected("bad public key") from exc
        self._key_value = value
        self._key_fetched_at = now
        return value

    def create_payment(self, plan, device, chat_id, user_id, promo="") -> PaymentResult:
        price = int(plan.get("price_rub") or 0)
        order_id = (
            f"sv-{int(chat_id)}-{plan['id']}-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        )
        expiration = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        response = _json_request(
            f"{self.api_url}/links",
            method="POST",
            headers=self._headers(),
            body={
                "amount": float(f"{price:.2f}"),
                "currency": self.currency,
                "description": f"TASKO VPN — {plan['title']}",
                "orderId": order_id,
                "successRedirectUrl": self.return_url,
                "failRedirectUrl": self.fail_url,
                "expirationDateTime": expiration,
                "type": "OneTime",
                "userId": str(int(user_id)),
            },
        )
        url = str(response.get("url") or "")
        if not url:
            raise RuntimeError("WATA вернула ответ без url платёжной ссылки")
        external_id = str(response.get("orderId") or order_id)
        if external_id != order_id:
            logger.warning("WATA изменила orderId: %s → %s", order_id, external_id)
        amount = f"{price}.00"
        link_id = str(response.get("id") or "")
        result = self.store.create(
            self.name,
            external_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            amount,
            self.currency,
            payload=str(promo or "") or link_id,
        )
        self.store.log(result.row_id, "created", external_id)
        return PaymentResult(result.row_id, external_id, url, amount, self.currency, result.duplicate)

    def status_details(self, external_id: str) -> tuple[str, str]:
        """Статус по orderId и «сырой» статус WATA. Не чаще 1 запроса/45 с."""
        now = time.time()
        cached = self._status_cache.get(external_id)
        previous = cached[1] if cached else "pending"
        if cached and now - cached[0] < WATA_STATUS_LIMIT_SECONDS:
            return previous, ""
        if now - self._last_status_call < WATA_STATUS_LIMIT_SECONDS:
            return previous, ""
        self._last_status_call = now
        query = urllib.parse.urlencode({"OrderId": external_id, "maxResultCount": 10})
        try:
            response = _json_request(
                f"{self.api_url}/v2/transactions?{query}", headers=self._headers()
            )
        except RuntimeError as exc:
            logger.debug("WATA: статус %s недоступен: %s", external_id, exc)
            self._status_cache[external_id] = (now, previous)
            return previous, ""
        items = response.get("items") if isinstance(response, dict) else None
        rows = items if isinstance(items, list) else []
        row = self.store.find_by_external(self.name, external_id)
        status = previous if previous == "paid" else "pending"
        raw_status = ""
        for item in rows:
            if not isinstance(item, dict):
                continue
            item_status = str(item.get("status") or "")
            if item_status not in ("Paid", "Declined"):
                continue
            if row and (
                not _amount_equal(item.get("amount"), row["amount"])
                or str(item.get("currency") or "").upper() != str(row["currency"]).upper()
            ):
                logger.warning("WATA: сумма/валюта транзакции %s не совпала", external_id)
                continue
            raw_status = item_status
            status = "paid" if item_status == "Paid" else "canceled"
            if status == "paid":
                break
        self._status_cache[external_id] = (now, status)
        return status, raw_status

    def check_status(self, external_id: str) -> str:
        return self.status_details(external_id)[0]

    def handle_webhook(self, path, headers, body) -> WebhookEvent | None:
        if not self.matches(path):
            return None
        signature = str(headers.get("X-Signature") or headers.get("x-signature") or "")
        if not signature:
            raise WebhookRejected("missing signature")
        public_key = self._public_key()
        if not verify_wata_signature(body, signature, public_key):
            raise WebhookRejected("bad signature")
        try:
            notification = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(notification, dict):
            return None
        if str(notification.get("kind") or "Payment") != "Payment":
            return None
        status_raw = str(notification.get("transactionStatus") or "")
        if status_raw not in ("Paid", "Declined"):
            return None
        order_id = str(notification.get("orderId") or "")
        if not order_id:
            return None
        row = self.store.find_by_external(self.name, order_id)
        if row is None:
            return None  # неизвестный заказ: 200, чтобы WATA не ретраила вечно
        terminal = str(notification.get("terminalPublicId") or "")
        if self.terminal_id and terminal and terminal != self.terminal_id:
            logger.warning("WATA: вебхук от чужого терминала")
            return None
        if (
            str(notification.get("currency") or "").upper() != str(row["currency"]).upper()
            or not _amount_equal(notification.get("amount"), row["amount"])
        ):
            logger.warning("WATA: сумма/валюта в вебхуке %s не совпала", order_id)
            return None
        status = "paid" if status_raw == "Paid" else "canceled"
        # Подписанный вебхук — источник финального статуса. Опрос API может
        # вернуть устаревший pending/canceled из-за лимита 1 запрос/45 с и
        # не должен откатывать уже подтверждённую оплату.
        self._status_cache[order_id] = (time.time(), status)
        return WebhookEvent(order_id, status, str(row["amount"]), str(row["currency"]))


class WataSbpProvider(WataProvider):
    """Нативный СБП через `POST /api/h2h/payments/sbp`.

    WATA отдаёт готовую `sbpLink` по СБП. Обязательные поля — `deviceData`,
    `ip` и `returnUrl`: deviceData генерируется checkout.js на сайте и
    передаётся переменной WATA_SBP_DEVICE_DATA, IP — WATA_SBP_IP.
    Статус и подписанный вебхук обрабатываются так же, как у карт WATA.
    """

    name = "wata_sbp"

    def __init__(self, store: PaymentStore, config: dict[str, Any]) -> None:
        super().__init__(store, config)
        self.device_data = str(config.get("wata_sbp_device_data") or "").strip()
        self.client_ip = str(config.get("wata_sbp_ip") or "").strip()
        self.webhook_path = str(
            config.get("wata_sbp_webhook_path") or "/webhook/wata-sbp"
        )

    def create_payment(self, plan, device, chat_id, user_id, promo="") -> PaymentResult:
        if not self.device_data or not self.client_ip:
            raise RuntimeError(
                "Для СБП WATA нужны WATA_SBP_DEVICE_DATA и WATA_SBP_IP "
                "(deviceData от checkout.js, публичный IP клиента)"
            )
        price = int(plan.get("price_rub") or 0)
        order_id = (
            f"sv-sbp-{int(chat_id)}-{plan['id']}-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        )
        response = _json_request(
            f"{self.api_url}/payments/sbp",
            method="POST",
            headers=self._headers(),
            body={
                "amount": float(f"{price:.2f}"),
                "currency": "RUB",
                "deviceData": self.device_data,
                "ip": self.client_ip,
                "returnUrl": self.return_url,
                "orderId": order_id,
                "userId": str(int(user_id)),
            },
        )
        url = str(response.get("sbpLink") or response.get("url") or "")
        if not url:
            raise RuntimeError("WATA вернула ответ без sbpLink")
        external_id = str(response.get("orderId") or order_id)
        amount = f"{price}.00"
        link_id = str(response.get("id") or "")
        result = self.store.create(
            self.name,
            external_id,
            str(plan["id"]),
            device,
            chat_id,
            user_id,
            amount,
            "RUB",
            payload=str(promo or "") or link_id,
        )
        self.store.log(result.row_id, "created", external_id)
        return PaymentResult(result.row_id, external_id, url, amount, "RUB", result.duplicate)


def hmac_equal(left: str, right: str) -> bool:
    """Сравнение секретов без утечки по времени ответа."""
    import hmac

    return hmac.compare_digest(str(left), str(right))


def make_webhook_server(bot: Any, host: str, port: int) -> ThreadingHTTPServer:
    """Минимальный HTTP-сервер только для вебхуков и healthcheck'а."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "ShieldVPN/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:
            safe_args = tuple(
                safe_webhook_path(arg) if isinstance(arg, str) else arg for arg in args
            )
            logger.debug(
                "webhook %s: " + fmt, safe_webhook_path(self.address_string()), *safe_args
            )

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
