# -*- coding: utf-8 -*-
"""Канонический фильтр публичных share-ссылок для TASKO VPN.

Правила намеренно жёсткие: в снимок попадают только VLESS с TLS/Reality,
Trojan с TLS, Hysteria2/hy2 и Shadowsocks с современным AEAD-методом.
SSR, обычный VMess, слабые SS-шифры и ссылки без защищённого транспорта
отклоняются. Модуль использует только стандартную библиотеку.

Флаг ``legacy=True`` нужен исключительно старому локальному парсеру
``netrun_worker.free_nodes``: он сохраняет совместимость с уже собранными
подписками, где VLESS/Trojan встречаются без явного ``security``. Канонический
вызов (без флага) всегда строгий.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

SECURE_VLESS = ("reality", "tls")
LINK_PROTOCOLS = ("vless", "trojan", "hysteria2", "hy2", "ss", "ssr", "vmess")

# Современные методы Xray/Shadowsocks-2022. Всё остальное (rc4-md5, aes-*-cfb,
# chacha20, "none" и мусор вроде Join_Bedin) считается слабым и отбрасывается.
STRONG_SS_METHODS = frozenset(
    {
        "2022-blake3-aes-128-gcm",
        "2022-blake3-aes-256-gcm",
        "2022-blake3-chacha20-poly1305",
        "aes-128-gcm",
        "aes-256-gcm",
        "chacha20-poly1305",
        "chacha20-ietf-poly1305",
    }
)

_LINK_RE = re.compile(
    r"\b((?:" + "|".join(LINK_PROTOCOLS) + r")://[^\s<>\"'`\)\]]+)",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def link_protocol(link: str) -> str | None:
    """Возвращает канонический протокол ссылки (hy2 → hysteria2)."""
    if not isinstance(link, str):
        return None
    try:
        scheme = (urlsplit(link.strip()).scheme or "").lower()
    except ValueError:
        return None
    if scheme == "hy2":
        return "hysteria2"
    return scheme if scheme in LINK_PROTOCOLS else None


def _clean(link: str) -> str:
    return _CONTROL_RE.sub("", link).strip()


def _split(link: str):
    return urlsplit(_clean(link))


def _query(split: Any) -> dict[str, str]:
    return dict(parse_qsl(split.query, keep_blank_values=True))


def _decode_b64(value: str) -> str | None:
    """Декодирует base64 из userinfo; поддерживает standard и urlsafe."""
    if not value:
        return None
    padded = value + "=" * (-len(value) % 4)
    for altchars in (None, b"-_"):
        try:
            data = padded.encode("ascii")
            raw = base64.b64decode(data, altchars=altchars, validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError):
            continue
        return raw.decode("utf-8", "ignore")
    return None


def _valid_host(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    return all(0 < len(label) <= 63 for label in host.split("."))


def extract_host_port_sni(link: str) -> tuple[str, int, str] | None:
    """Достаёт (host, port, sni) из share-ссылки.

    Порт по умолчанию 443, для ss — 8388. Если SNI не задан, возвращается host.
    """
    try:
        split = _split(link)
        host = (split.hostname or "").lower()
        port = split.port
    except ValueError:
        return None
    if not _valid_host(host):
        return None
    if port is None:
        port = 8388 if (split.scheme or "").lower() == "ss" else 443
    if not (0 < port <= 65535):
        return None
    params = _query(split)
    sni = (
        params.get("sni")
        or params.get("serverName")
        or params.get("host")
        or host
    ).strip()
    return host, port, sni


def parse_vless(link: str, *, require_secure: bool = True) -> dict[str, Any] | None:
    """Разбирает VLESS. По умолчанию требует security=tls|reality."""
    if link_protocol(link) != "vless":
        return None
    split = _split(link)
    user = unquote(split.username or "").strip()
    address = extract_host_port_sni(link)
    if not user or address is None:
        return None
    params = _query(split)
    security = (params.get("security") or "").strip().lower()
    if require_secure and security not in SECURE_VLESS:
        return None
    host, port, sni = address
    return {
        "protocol": "vless",
        "uuid": user,
        "host": host,
        "port": port,
        "sni": sni,
        "security": security,
        "network": (params.get("type") or params.get("network") or "tcp").strip().lower(),
        "flow": (params.get("flow") or "").strip().lower(),
        "link": _clean(link),
    }


def parse_trojan(link: str, *, require_tls: bool = True) -> dict[str, Any] | None:
    """Разбирает Trojan. По умолчанию требует TLS через security/tls."""
    if link_protocol(link) != "trojan":
        return None
    split = _split(link)
    password = unquote(split.username or "").strip()
    address = extract_host_port_sni(link)
    if not password or address is None:
        return None
    params = _query(split)
    tls = (
        (params.get("security") or "").strip().lower() == "tls"
        or (params.get("tls") or "").strip().lower() in {"1", "true", "yes"}
    )
    if require_tls and not tls:
        return None
    host, port, sni = address
    return {
        "protocol": "trojan",
        "password": password,
        "host": host,
        "port": port,
        "sni": sni,
        "security": "tls" if tls else "",
        "link": _clean(link),
    }


def parse_hy2(link: str) -> dict[str, Any] | None:
    """Разбирает hysteria2:// и hy2:// (QUIC/TLS по умолчанию)."""
    if link_protocol(link) not in ("hysteria2",):
        return None
    split = _split(link)
    params = _query(split)
    auth = (
        params.get("auth")
        or params.get("password")
        or unquote(split.username or "")
    ).strip()
    address = extract_host_port_sni(link)
    if not auth or address is None:
        return None
    host, port, sni = address
    return {
        "protocol": "hysteria2",
        "auth": auth,
        "host": host,
        "port": port,
        "sni": sni,
        "link": _clean(link),
    }


def parse_ss(link: str) -> dict[str, Any] | None:
    """Разбирает Shadowsocks и пропускает только сильные AEAD-методы."""
    if link_protocol(link) != "ss":
        return None
    split = _split(link)
    user = split.username or ""
    method = password = ""
    decoded = _decode_b64(user)
    if decoded and ":" in decoded:
        method, password = decoded.split(":", 1)
    else:
        plain = unquote(user)
        if ":" in plain:
            method, password = plain.split(":", 1)
        else:
            legacy = _decode_b64(split.netloc) or ""
            if "@" in legacy:
                legacy = legacy.rsplit("@", 1)[1]
            if ":" in legacy:
                method, password = legacy.split(":", 1)
    if method.strip().lower() not in STRONG_SS_METHODS or not password:
        return None
    address = extract_host_port_sni(link)
    if address is None:
        return None
    host, port, sni = address
    return {
        "protocol": "ss",
        "method": method.strip().lower(),
        "host": host,
        "port": port,
        "sni": sni,
        "link": _clean(link),
    }


def parse_vmess(link: str) -> dict[str, Any] | None:
    """Только для legacy-парсера: обычный VMess каноническим фильтром не принимается."""
    if link_protocol(link) != "vmess":
        return None
    split = _split(link)
    payload = json.loads(_decode_b64(unquote(split.username or "")) or _decode_b64(split.netloc) or "")
    if not isinstance(payload, dict) or not (payload.get("id") and (payload.get("add") or split.hostname)):
        return None
    host = str(payload.get("add") or split.hostname or "").lower()
    try:
        port = int(payload.get("port") or split.port or 443)
    except (TypeError, ValueError):
        return None
    if not _valid_host(host) or not (0 < port <= 65535):
        return None
    return {
        "protocol": "vmess",
        "host": host,
        "port": port,
        "sni": str(payload.get("sni") or payload.get("host") or host),
        "link": _clean(link),
    }


def is_supported_link(link: str, *, legacy: bool = False) -> bool:
    """Каноническая проверка ссылки.

    ``legacy=True`` включается только старым локальным парсером воркера: он
    допускает VLESS/Trojan без security и обычный VMess, чтобы не сломать уже
    сохранённые подписки. SSR и слабые SS-шифры отклоняются в любом режиме.
    """
    protocol = link_protocol(link)
    if protocol == "vless":
        return parse_vless(link, require_secure=not legacy) is not None
    if protocol == "trojan":
        return parse_trojan(link, require_tls=not legacy) is not None
    if protocol == "hysteria2":
        return parse_hy2(link) is not None
    if protocol == "ss":
        return parse_ss(link) is not None
    if protocol == "vmess" and legacy:
        try:
            return parse_vmess(link) is not None
        except (ValueError, TypeError):
            return False
    return False


def extract_links(text: str) -> list[str]:
    """Достаёт ссылки из текста или base64-подписки, не обращаясь к сети."""
    body = str(text or "")
    if not _LINK_RE.search(body):
        # Подписка часто приходит одним base64-блоком без переносов строк.
        compact = "".join(body.split())
        if compact:
            for candidate in (compact, compact.replace("-", "+").replace("_", "/")):
                decoded = _decode_b64(candidate)
                if decoded and _LINK_RE.search(decoded):
                    body = decoded
                    break
    links: list[str] = []
    for match in _LINK_RE.finditer(body):
        link = _CONTROL_RE.sub("", match.group(1)).rstrip(".,;")
        if link:
            links.append(link)
    return links
