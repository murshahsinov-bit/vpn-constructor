# -*- coding: utf-8 -*-
"""Shared link filter for TASKO VPN subscription/node sources.

Accepts working proxy profiles: VLESS, Trojan, VMess, Shadowsocks (and Hysteria2/hy2).
Parser is intentionally permissive; liveness is validated by the builder.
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
    """Return normalized protocol name (hy2 -> hysteria2) or None."""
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
    """Decode base64 (standard or URL-safe). Returns decoded UTF-8 text or None."""
    if not value:
        return None
    s = "".join(str(value).split())
    if len(s) < 8:
        return None
    padded = s + "=" * (-len(s) % 4)
    candidates = [
        (padded, None),
        (padded, b"-_"),
        (s.replace("-", "+").replace("_", "/") + "=" * (-len(s.replace("-", "+").replace("_", "/")) % 4), None),
    ]
    seen: set[tuple[str, object]] = set()
    for candidate, altchars in candidates:
        key = (candidate, altchars)
        if key in seen:
            continue
        seen.add(key)
        try:
            raw = base64.b64decode(candidate.encode("ascii"), altchars=altchars, validate=False)
        except (binascii.Error, ValueError, UnicodeEncodeError):
            continue
        if not raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", "ignore")
        printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
        if printable / max(1, len(text)) < 0.85:
            continue
        return text
    return None


def _maybe_decode_b64_layers(value: str, *, max_layers: int = 3) -> str | None:
    """Try to decode nested/URL-safe base64 layers into text containing links."""
    current = "".join(str(value or "").split())
    if not current:
        return None
    best: str | None = None
    for _ in range(max(1, max_layers)):
        decoded = _decode_b64(current)
        if not decoded:
            break
        best = decoded
        if _LINK_RE.search(decoded):
            return decoded
        compact = "".join(decoded.split())
        # Continue only if it still looks like base64 payload.
        if len(compact) < 16 or re.fullmatch(r"[A-Za-z0-9+/_=-]+", compact) is None:
            break
        current = compact
    return best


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
    """Return (host, port, sni) for a share link."""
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
    """Parse VLESS. Requires security=tls|reality by default."""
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
    """Parse Trojan. Requires TLS by default."""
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
    """Parse hysteria2:// or hy2://."""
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
    """Parse Shadowsocks and allow only strong AEAD methods."""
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
    """Parse VMess link (permissive; liveness checked by builder)."""
    if link_protocol(link) != "vmess":
        return None
    split = _split(link)
    try:
        payload = json.loads(_decode_b64(unquote(split.username or "")) or _decode_b64(split.netloc) or "{}")
    except Exception:
        return None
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
    """Return True when link is a supported working profile."""
    protocol = link_protocol(link)
    if protocol == "vless":
        # Permissive: accept VLESS; runtime validation decides liveness.
        return parse_vless(link, require_secure=False) is not None or parse_vless(link, require_secure=not legacy) is not None
    if protocol == "trojan":
        return parse_trojan(link, require_tls=False) is not None or parse_trojan(link, require_tls=not legacy) is not None
    if protocol == "hysteria2":
        return parse_hy2(link) is not None
    if protocol == "ss":
        return parse_ss(link) is not None
    if protocol == "vmess":
        try:
            return parse_vmess(link) is not None
        except (ValueError, TypeError):
            return False
    return False


def extract_links(text: str) -> list[str]:
    """Extract proxy links from raw text, HTML (t.me/s) or base64 subscriptions."""
    body = str(text or "")
    # Decode HTML entities that may hide links in t.me web previews.
    if "&" in body:
        body = (
            body.replace("&amp;", "&")
            .replace("&quot;", '"')
            .replace("&#39;", "'")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
        )

    if not _LINK_RE.search(body):
        compact = "".join(body.split())
        if compact:
            # Try multi-layer URL-safe/standard base64 decode.
            decoded = _maybe_decode_b64_layers(compact, max_layers=3)
            if decoded and _LINK_RE.search(decoded):
                body = decoded
            else:
                # As a fallback, also try URL-safe normalized single pass.
                for candidate in (compact, compact.replace("-", "+").replace("_", "/")):
                    decoded2 = _decode_b64(candidate)
                    if decoded2 and _LINK_RE.search(decoded2):
                        body = decoded2
                        break

    links: list[str] = []
    for match in _LINK_RE.finditer(body):
        link = _CONTROL_RE.sub("", match.group(1)).rstrip(".,;")
        if link:
            links.append(link)
    # Deduplicate while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for link in links:
        if link in seen:
            continue
        seen.add(link)
        out.append(link)
    return out
