# -*- coding: utf-8 -*-
"""Собирает офлайн-таблицу «IP -> страна» для воркера.

Зачем: публичные подписки часто приходят без флага страны в названии, и в
списке серверов появляется «Сервер · 95.85.232.83». Чтобы выбор страны в
приложении работал для всех узлов, воркер определяет страну по IP.

Данные: ipverse/rir-ip (CC0-1.0) — агрегированные блоки IPv4 по странам,
собранные из делегирований RIR. Скрипт скачивает архив, превращает CIDR в
диапазоны и пакует их в `netrun_worker/data/ip2country.bin.z`:

    запись = start:uint32, end:uint32, code:2 байта (ASCII), zlib

Запуск: C:\\Python315\\python.exe scripts\\build_ip2country.py
"""

from __future__ import annotations

import io
import ipaddress
import struct
import urllib.request
import zipfile
import zlib
from pathlib import Path

ARCHIVE = "https://codeload.github.com/ipverse/rir-ip/zip/refs/heads/master"
TARGET = (
    Path(__file__).resolve().parent.parent
    / "netrun_worker"
    / "data"
    / "ip2country.bin.z"
)


def _records() -> list[tuple[int, int, bytes]]:
    print("скачиваю rir-ip...")
    with urllib.request.urlopen(ARCHIVE, timeout=600) as response:
        payload = response.read()
    records: list[tuple[int, int, bytes]] = []
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = [
            name
            for name in archive.namelist()
            if name.endswith("/ipv4-aggregated.txt") and "/country/" in name
        ]
        print(f"файлов стран: {len(names)}")
        for name in names:
            code = name.split("/country/", 1)[1].split("/", 1)[0].upper()
            if len(code) != 2 or not code.isalpha():
                continue
            for line in archive.read(name).decode("utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    network = ipaddress.ip_network(line, strict=False)
                except ValueError:
                    continue
                if network.version != 4:
                    continue
                records.append(
                    (
                        int(network.network_address),
                        int(network.broadcast_address),
                        code.encode("ascii"),
                    )
                )
    records.sort(key=lambda item: item[0])
    return records


def main() -> None:
    records = _records()
    raw = b"".join(struct.pack("<II2s", start, end, code) for start, end, code in records)
    packed = zlib.compress(raw, 9)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(packed)
    print(
        f"{TARGET}: {len(records)} диапазонов, "
        f"{len(raw) / 1024 / 1024:.2f} МБ -> {len(packed) / 1024:.0f} КБ"
    )


if __name__ == "__main__":
    main()
