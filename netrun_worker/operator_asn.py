"""Best-effort operator detection by client IP/ASN.

The worker already sees the client IP when it serves a subscription. This module
maps an IP to a Russian mobile operator ASN using a free public lookup service,
so Android can pick a zero-rating profile without requesting READ_PHONE_STATE.

Only operator metadata is cached. No token, license or client identifier is
stored, and no secret value appears in logs.
"""

from __future__ import annotations

import ipaddress
import threading
import time
from typing import Any, Callable

import requests

CACHE_TTL = 3_600
LOOKUP_URL = "https://ipwho.is/{ip}?fields=connection.asn,connection.org"
TIMEOUT = 1.5

# ASN and organisation fragments found in public IP intelligence responses.
# PLMN codes match ShieldOperatorDetector on the client.
_OPERATOR_HINTS: tuple[tuple[str, str, str], ...] = (
    ("8359", "mts", "250-01"),
    ("31133", "megafon", "250-02"),
    ("28761", "beeline", "250-99"),
    ("3243", "beeline", "250-99"),
    ("15954", "tele2", "250-20"),
    ("8369", "tele2", "250-20"),
    ("3216", "sbermobile", "250-50"),
    ("49505", "sber", "250-50"),
    ("gazprombank", "gazprombank", "250-45"),
)

_CACHE: dict[str, tuple[float, dict[str, str]]] = {}
_LOCK = threading.Lock()


def _clean_ip(raw: str | None) -> str:
    value = (raw or "").strip()
    if "," in value:
        value = value.split(",", 1)[0].strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ""


def _match_operator(asn: str, org: str) -> tuple[str, str]:
    haystack = f"{asn} {org}".lower()
    for asn_hint, org_hint, plmn in _OPERATOR_HINTS:
        if asn_hint and asn_hint.lower() in haystack:
            return plmn, org_hint
        if org_hint and org_hint.lower() in haystack:
            return plmn, org_hint
    return "", ""


def _fetch(ip: str, fetcher: Callable[[str], Any] | None = None) -> dict[str, Any]:
    if fetcher is not None:
        return fetcher(ip)
    response = requests.get(LOOKUP_URL.format(ip=ip), timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def resolve_operator(raw_ip: str | None, fetcher: Callable[[str], Any] | None = None) -> dict[str, str]:
    """Return ``{"plmn", "operator", "asn"}``; empty fields mean "unknown"."""
    ip = _clean_ip(raw_ip)
    empty = {"plmn": "", "operator": "", "asn": ""}
    if not ip:
        return empty

    now = time.time()
    with _LOCK:
        cached = _CACHE.get(ip)
        if cached and cached[0] > now:
            return dict(cached[1])

    try:
        payload = _fetch(ip, fetcher)
    except Exception:
        # Never break subscriptions because a free third-party lookup is down.
        with _LOCK:
            _CACHE[ip] = (now + 60, empty)
        return empty

    connection = payload.get("connection") if isinstance(payload, dict) else None
    connection = connection if isinstance(connection, dict) else {}
    asn = str(connection.get("asn") or "").strip()
    org = str(connection.get("org") or "").strip()
    plmn, operator = _match_operator(asn, org)
    result = {"plmn": plmn, "operator": operator, "asn": asn}
    with _LOCK:
        _CACHE[ip] = (now + CACHE_TTL, result)
    return result


def clear_cache() -> None:
    """Testing helper; also used when an operator database is refreshed."""
    with _LOCK:
        _CACHE.clear()
