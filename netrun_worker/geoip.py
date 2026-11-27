# -*- coding: utf-8 -*-
"""Офлайн-определение страны по IP (для имён серверов без флага).

Публичные подписки часто приходят с рекламными названиями без страны, и в
списке серверов появляется «Сервер · 95.85.232.83». Чтобы выбор страны в
приложении работал для всех узлов, воркер смотрит страну по IP.

Таблица лежит в `data/ip2country.bin.z` (собирается
`scripts/build_ip2country.py` из ipverse/rir-ip, CC0-1.0). Формат: zlib-поток
из записей `<II2s>` — начало, конец диапазона и двухбуквенный код страны.

Модуль не падает, если таблицы нет: тогда `country_code()` возвращает None и
воркер работает как раньше, с именем «Сервер · host».
"""

from __future__ import annotations

import bisect
import ipaddress
import socket
import struct
import zlib
from array import array
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "ip2country.bin.z"

_starts: array | None = None
_ends: array | None = None
_codes: list[str] = []
_resolved: dict[str, str | None] = {}


def _load(path: Path | None = None) -> bool:
    """Загружает таблицу один раз. False — таблицы нет или она повреждена."""
    global _starts, _ends, _codes
    if _starts is not None:
        return True
    source = path or DATA_PATH
    try:
        raw = zlib.decompress(source.read_bytes())
    except (OSError, zlib.error):
        _starts, _ends, _codes = array("I"), array("I"), []
        return False
    starts = array("I")
    ends = array("I")
    codes: list[str] = []
    record = struct.Struct("<II2s")
    for start, end, code in record.iter_unpack(raw):
        starts.append(start)
        ends.append(end)
        codes.append(code.decode("ascii", errors="replace"))
    _starts, _ends, _codes = starts, ends, codes
    return True


def ip_to_country(value: str | int) -> str | None:
    """Двухбуквенный код страны для IPv4-адреса или None."""
    if not _load():
        return None
    try:
        number = int(value) if isinstance(value, int) else int(ipaddress.ip_address(value))
    except ValueError:
        return None
    if not 0 <= number <= 0xFFFFFFFF:
        return None
    index = bisect.bisect_right(_starts, number) - 1
    if index < 0 or number > _ends[index]:
        return None
    return _codes[index]


def country_code(host: str, resolve: bool = True) -> str | None:
    """Код страны для IP или домена. Домены резолвятся один раз и кэшируются."""
    host = (host or "").strip().strip("[]").lower()
    if not host:
        return None
    direct = ip_to_country(host)
    if direct:
        return direct
    if not resolve:
        return None
    if host in _resolved:
        return _resolved[host]
    result: str | None = None
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError, ValueError):
        infos = []
    for info in infos:
        address = info[4][0]
        result = ip_to_country(address)
        if result:
            break
    _resolved[host] = result
    return result
