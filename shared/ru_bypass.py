# -*- coding: utf-8 -*-
"""Бесплатные клиентские меры для сетей с фильтрацией и мобильного интернета.

Модуль не поднимает прокси и не меняет сервер: он только нормализует выдаваемые
VLESS-ссылки так, чтобы клиентские реализованные механизмы обхода работали
одинаково во всех приложениях:

* uTLS-ротация отпечатков (chrome/firefox/safari/ios) для снижения устойчивости
  фильтрации по одному отпечатку TLS;
* XHTTP перед TCP+Vision в мобильном Auto — меньше TLS-рукопожатий на одну
  сессию;
* block QUIC (UDP/443) уже включён в маршрутизации приложения.

Функции чистые: их можно тестировать без сети и без вызова Bot API.
"""

from __future__ import annotations

from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

                                                       
RU_TLS_FINGERPRINT = "firefox"
                                                                              
RU_TLS_FINGERPRINTS = ["chrome", "firefox", "safari", "ios"]
                                                                                                
OPERATOR_FRAGMENT_PARAMS = {
    "fragment": "1-3,10-20,tlshello",
    "fragmentPackets": "tlshello",
    "fragmentLength": "1-3",
    "fragmentInterval": "10-20",
}


def _fingerprint_for(link: str, index: int, rotate: bool) -> str:
    if not rotate:
        return RU_TLS_FINGERPRINT
    seed = f"{index}|{link}"
    return RU_TLS_FINGERPRINTS[sum(ord(ch) for ch in seed) % len(RU_TLS_FINGERPRINTS)]


def harden_vless_link(
    link: str,
    *,
    index: int = 0,
    rotate_fp: bool = False,
    operator_fragment: bool = False,
) -> str:
    """Возвращает VLESS-ссылку с каноническим fp и опциональными fragment-параметрами."""
    raw = unescape((link or "").strip())
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "vless" or not parsed.netloc:
        return raw

    pairs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)]
    drop = {"fp"}
    if operator_fragment:
        drop.update(OPERATOR_FRAGMENT_PARAMS.keys())
    kept = [(k, v) for k, v in pairs if k.strip().lower() not in drop]
    kept.append(("fp", _fingerprint_for(raw, index, rotate_fp)))
    if operator_fragment:
        for key, value in OPERATOR_FRAGMENT_PARAMS.items():
            kept.append((key, value))
    query = urlencode(kept, doseq=True).replace("%2C", ",")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))


def harden_feed(data: bytes, *, rotate_fp: bool = False, operator_fragment: bool = False) -> bytes:
    """Применяет hardening ко всем ссылкам текстового фида."""
    lines: list[str] = []
    idx = 0
    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "://" not in line:
            lines.append(raw)
            continue
        lines.append(
            harden_vless_link(
                line,
                index=idx,
                rotate_fp=rotate_fp,
                operator_fragment=operator_fragment,
            )
        )
        idx += 1
    return ("\n".join(lines) + "\n").encode("utf-8")


def harden_operator_feed(data: bytes) -> bytes:
    """Операторский фид: ротация uTLS и fragment-параметры."""
    return harden_feed(data, rotate_fp=True, operator_fragment=True)


def parse_ru_transit_candidates(text: str) -> list[str]:
    """Извлекает vless/trojan/ss ссылки из открытого текстового источника (RU transit)."""
    candidates: list[str] = []
    seen: set[str] = set()
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "://" not in line:
            continue
                                                               
        scheme = line.split(":", 1)[0].lower()
        if scheme not in {"vless", "trojan", "ss", "vmess"}:
            continue
        key = line.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        candidates.append(line)
    return candidates


def _query(link: str, key: str) -> str:
    parsed = urlsplit(link.strip())
    for item in parsed.query.split("&"):
        name, _, value = item.partition("=")
        if name.lower() == key:
            return value.lower()
    return ""


def transport_rank(link: str) -> int:
    """Приоритет транспорта для мобильного Auto: XHTTP, TCP+Vision, остальное."""
    parsed = urlsplit(link.strip())
    if parsed.scheme.lower() != "vless":
        return 3
    network = _query(link, "type") or _query(link, "network") or "tcp"
    if network == "raw":
        network = "tcp"
    security = _query(link, "security")
    if network == "xhttp" and security == "reality":
        return 0
    if network == "tcp" and security == "reality" and "vision" in _query(link, "flow"):
        return 1
    return 2


def pick_mobile_auto(links: list[str]) -> str | None:
    """Выбирает одну лучшую для мобильной сети ссылку и hardening-итог."""
    candidates = [link.strip() for link in links if link.strip()]
    if not candidates:
        return None
    ranked = sorted(
        enumerate(candidates),
        key=lambda pair: (transport_rank(pair[1]), pair[0]),
    )
    return harden_vless_link(ranked[0][1])
