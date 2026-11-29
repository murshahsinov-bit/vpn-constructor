"""Operator-aware белые списки для Auto-режима TASKO VPN / INCY.

Модуль не «взламывает» оператора: он определяет PLMN SIM-карты, выбирает
профиль с SNI/транспортом из операторского белого списка и предпочитает такие
узлы в фиде. Честные ограничения описаны в operator_data.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

try:  # запуск как пакет: python -m netrun_worker.app
    from .ru_bypass import harden_vless_link
except ImportError:  # запуск как скрипт: python netrun_worker/app.py
    from ru_bypass import harden_vless_link  # type: ignore[no-redef]

DATA_PATH = Path(__file__).with_name("operator_data.json")


def load_data(path: str | Path | None = None) -> dict[str, Any]:
    source = Path(path) if path is not None else DATA_PATH
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"operators": {}, "shared_domains": [], "default": {}}
    return raw if isinstance(raw, dict) else {}


def normalize_plmn(value: str | None) -> str:
    """Приводит PLMN из TelephonyManager к виду ``250-01``."""
    if not value:
        return ""
    raw = "".join(ch for ch in str(value) if ch.isdigit())
    if len(raw) == 5:
        return f"{raw[:3]}-{raw[3:]}"
    if len(raw) == 6 and raw.startswith("250"):
        return f"{raw[:3]}-{raw[3:5]}"
    return ""


def operator_for_plmn(plmn: str | None, data: dict[str, Any] | None = None) -> dict[str, Any]:
    source = load_data() if data is None else data
    code = normalize_plmn(plmn)
    profile = dict(source.get("operators", {}).get(code, source.get("default", {})))
    profile["plmn"] = code
    profile["name"] = profile.get("name") or source.get("default", {}).get("name") or "Оператор"
    return profile


def _host_matches(value: str, candidates: list[str]) -> bool:
    host = value.strip().lower().rstrip(".")
    if not host:
        return False
    for candidate in candidates:
        target = candidate.strip().lower().rstrip(".")
        if not target:
            continue
        if host == target or host.endswith("." + target):
            return True
    return False


def _link_query(link: str) -> dict[str, str]:
    try:
        return dict(parse_qsl(urlsplit(link).query, keep_blank_values=True))
    except ValueError:
        return {}


def score_link(link: str, profile: dict[str, Any], data: dict[str, Any] | None = None) -> int:
    """Оценивает ссылку для данного оператора; -1 — непригодна."""
    source = load_data() if data is None else data
    try:
        parsed = urlsplit(link)
    except ValueError:
        return -1
    if parsed.scheme != "vless":
        return -1
    query = _link_query(link)
    sni = query.get("sni") or query.get("host") or parsed.hostname or ""
    transport = (query.get("type") or "").lower()
    security = (query.get("security") or "").lower()
    fingerprint = (query.get("fp") or "").lower()

    score = 0
    if _host_matches(sni, [str(x) for x in profile.get("sni", [])]):
        score += 10
    if _host_matches(sni, [str(x) for x in source.get("shared_domains", [])]):
        score += 5
    preferred = [str(x).lower() for x in profile.get("transport", [])]
    if transport in preferred:
        score += max(0, 3 - preferred.index(transport))
    if security in {"reality", "tls"}:
        score += 2
    if fingerprint == str(profile.get("fingerprint", "")).lower():
        score += 1
    return score


def _rename(link: str, name: str) -> str:
    parsed = urlsplit(link)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, name))


def pick_operator_links(
    links: list[str],
    plmn: str | None,
    limit: int = 8,
    data: dict[str, Any] | None = None,
) -> list[str]:
    """Возвращает лучшие ссылки под оператора, уже с firefox fingerprint."""
    source = load_data() if data is None else data
    profile = operator_for_plmn(plmn, source)
    scored: list[tuple[int, int, str]] = []
    for index, raw in enumerate(links):
        link = (raw or "").strip()
        score = score_link(link, profile, source)
        if score < 0:
            continue
        scored.append((score, -index, link))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    result: list[str] = []
    seen: set[str] = set()
    for _score, _order, link in scored:
        hardened = harden_vless_link(link)
        identity = urlsplit(hardened).netloc
        if identity in seen:
            continue
        seen.add(identity)
        result.append(hardened)
        if len(result) >= max(1, limit):
            break
    return result


def operator_feed(
    data: bytes,
    plmn: str | None,
    limit: int = 8,
    source: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Готовый TXT-фид: первая строка — Auto под оператора, остальные — запасные."""
    config = load_data() if source is None else source
    profile = operator_for_plmn(plmn, config)
    links = [line.strip() for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()]
    picked = pick_operator_links(links, plmn, limit=limit, data=config)
    if not picked:
        return "", profile["name"]
    body = [_rename(picked[0], f"Auto · {profile['name']}")]
    for index, link in enumerate(picked[1:], start=1):
        body.append(_rename(link, f"Запас {index} · {profile['name']}"))
    return "\n".join(body) + "\n", profile["name"]


def routing_domains(plmn: str | None, data: dict[str, Any] | None = None) -> list[str]:
    """Домены для zerorating-правил: SNI operатора + общий белый список."""
    source = load_data() if data is None else data
    profile = operator_for_plmn(plmn, source)
    merged = list(profile.get("sni", [])) + list(source.get("shared_domains", []))
    seen: set[str] = set()
    result: list[str] = []
    for domain in merged:
        clean = str(domain).strip().lower().rstrip(".")
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result
