# -*- coding: utf-8 -*-
"""Отзыв самодостаточных лицензий без изменения формата токена.

В файле хранится только SHA-256 токена: сами лицензии и секреты никогда не
попадают в список. Старые токены работают до явного отзыва.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("netrun-worker.revocations")

MAX_ENTRIES = 20_000


def fingerprint(token: str) -> str:
    return hashlib.sha256((token or "").strip().encode("utf-8")).hexdigest()


class RevocationLedger:
    """Мини-LEDGER отозванных токенов с очисткой по истечении срока."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._items: dict[str, int] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._path is None or not self._path.exists():
            return
        try:
            data: Any = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("не удалось прочитать список отзывов: %s", exc)
            return
        if isinstance(data, dict):
            self._items = {
                str(key): int(value)
                for key, value in (data.get("revoked") or {}).items()
                if isinstance(value, (int, float))
            }

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(dir=str(self._path.parent), prefix=".revocations-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"revoked": self._items}, handle, ensure_ascii=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, self._path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
        except OSError as exc:
            logger.warning("не удалось сохранить список отзывов: %s", exc)

    def revoke(self, token: str, *, expires_at: int = 0) -> None:
        if not (token or "").strip():
            return
        with self._lock:
            self._load()
            now = int(time.time())
            self._items = {
                key: value for key, value in self._items.items() if value > now
            }
            # Год — запасной максимум для токенов без известного exp.
            self._items[fingerprint(token)] = int(expires_at or now + 366 * 86_400)
            if len(self._items) > MAX_ENTRIES:
                self._items = dict(
                    sorted(self._items.items(), key=lambda pair: pair[1])[-MAX_ENTRIES:]
                )
            self._save()

    def is_revoked(self, token: str) -> bool:
        fp = fingerprint(token)
        if not fp:
            return False
        with self._lock:
            self._load()
            expires = self._items.get(fp)
            if expires is None:
                return False
            if expires <= int(time.time()):
                self._items.pop(fp, None)
                self._save()
                return False
            return True


def ledger_from_env() -> RevocationLedger:
    configured = os.getenv("DATA_DIR", "").strip()
    data_dir = Path(configured).resolve() if configured else Path(__file__).resolve().parent / "data"
    return RevocationLedger(os.getenv("REVOCATION_STORE", str(data_dir / "revocations.json")))
