# -*- coding: utf-8 -*-
"""Необязательная привязка лицензии к устройству (HWID).

В файле хранятся только хэши: device_id -> SHA256(лицензии). Старые токены без
hwid остаются рабочими; первая активация с device_id привязывает их к устройству.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

MAX_ENTRIES = 20_000


def fingerprint(token: str) -> str:
    return hashlib.sha256((token or "").strip().encode("utf-8")).hexdigest()


class HwidLedger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("devices"), dict):
                if not isinstance(data.get("tokens"), dict):
                    # Файлы предыдущей версии помнили только device -> token.
                    devices = data["devices"]
                    data["tokens"] = {
                        value: device for device, value in devices.items()
                        if isinstance(value, str)
                    }
                return data
        except (OSError, ValueError, TypeError):
            pass
        return {"devices": {}, "tokens": {}}

    def _write(self, data: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".hwid-", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, separators=(",", ":"), sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def bound_to(self, device_id: str) -> str | None:
        if not device_id:
            return None
        value = self._read()["devices"].get(device_id)
        return str(value) if isinstance(value, str) else None

    def claim(self, device_id: str, token: str) -> bool:
        """True, если устройство свободно или уже привязано к этому токену."""
        if not device_id:
            return False
        fp = fingerprint(token)
        data = self._read()
        devices = data["devices"]
        tokens = data["tokens"]
        current = devices.get(device_id)
        if current is not None and current != fp:
            return False
        # Один токен не может быть привязан к двум разным устройствам: иначе
        # достаточно взять чужой device_id и активировать тот же ключ повторно.
        owner = tokens.get(fp)
        if owner is not None and owner != device_id:
            return False
        if len(devices) >= MAX_ENTRIES and current is None:
            # Не растим бесконечно: старые записи теряются только при переполнении.
            devices.clear()
            tokens.clear()
        devices[device_id] = fp
        tokens[fp] = device_id
        data["checked_at"] = int(time.time())
        self._write(data)
        return True

    def matches(self, device_id: str, token: str) -> bool:
        return self.bound_to(device_id) == fingerprint(token)


def ledger_from_env() -> HwidLedger:
    default = Path(__file__).resolve().parent / "data" / "hwid.json"
    return HwidLedger(os.environ.get("HWID_STORE", str(default)))
