# -*- coding: utf-8 -*-
import struct
import zlib

from netrun_worker import geoip


def _write_table(path, records):
    raw = b"".join(
        struct.pack("<II2s", start, end, code.encode("ascii"))
        for start, end, code in records
    )
    path.write_bytes(zlib.compress(raw))
    return path


def _fresh(monkeypatch):
    monkeypatch.setattr(geoip, "_starts", None)
    monkeypatch.setattr(geoip, "_ends", None)
    monkeypatch.setattr(geoip, "_codes", [])
    monkeypatch.setattr(geoip, "_resolved", {})


def test_ip_to_country_uses_ranges(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    table = _write_table(
        tmp_path / "table.bin.z",
        [
            (0x0A000000, 0x0A0000FF, "NL"),  # 10.0.0.0/24
            (0xC0A80000, 0xC0A800FF, "DE"),  # 192.168.0.0/24
        ],
    )
    assert geoip._load(table)
    assert geoip.ip_to_country("10.0.0.5") == "NL"
    assert geoip.ip_to_country(0xC0A80010) == "DE"
    assert geoip.ip_to_country("10.0.1.5") is None
    assert geoip.ip_to_country("not-an-ip") is None


def test_missing_table_degrades_gracefully(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    assert geoip._load(tmp_path / "nope.bin.z") is False
    assert geoip.ip_to_country("8.8.8.8") is None


def test_shipped_table_knows_public_ranges(monkeypatch):
    _fresh(monkeypatch)
    # 8.8.8.8 — Google, США; 127.0.0.1 в таблице отсутствует.
    assert geoip.ip_to_country("8.8.8.8") == "US"
    assert geoip.ip_to_country("127.0.0.1") is None
