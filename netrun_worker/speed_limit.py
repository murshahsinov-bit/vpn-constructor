"""Единая политика ограничения скорости, измеренная по всем локальным серверам.

Значения хранятся в speed_policy.json. Поле `finalmask.quicParams` с
brutalUp/brutalDown добавляется только туда, где Xray реально применяет Brutal:
QUIC/Hysteria2. Для VLESS TCP/XHTTP ядро не имеет встроенного лимитера Brutal,
поэтому вместо неработающих параметров в JSON-подписки и конфиги добавляются
безопасные лимиты `policy.levels.0` (bufferSize/connIdle/uplinkOnly/downlinkOnly),
чтобы снизить нагрузку на публичные узлы.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

POLICY_PATH = Path(__file__).with_name("speed_policy.json")

# Протоколы, которые не являются прокси-аутбаундом и не должны ограничиваться.
_PASS_THROUGH_PROTOCOLS = {"freedom", "blackhole", "dns", "loopback"}
_PASS_THROUGH_TAGS = {"direct", "block", "dns"}


def load_policy(path: str | Path | None = None) -> dict[str, Any]:
    """Читает измеренную политику; при отсутствии файла возвращает нули."""
    source = Path(path) if path is not None else POLICY_PATH
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "download_mbps": 0.0,
            "upload_mbps": 0.0,
            "servers_tested": 0,
            "servers_passed": 0,
            "measured_at": "",
            "method": "",
        }
    return raw if isinstance(raw, dict) else {}


def bandwidth_string(mbps: float) -> str:
    """Формат Bandwidth из Xray-core: число с суффиксом Mbps."""
    try:
        value = float(mbps)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return f"{value:.6f}Mbps"


def policy_headers(policy: dict[str, Any] | None = None) -> dict[str, str]:
    data = load_policy() if policy is None else policy
    headers: dict[str, str] = {}
    down = bandwidth_string(data.get("download_mbps", 0))
    up = bandwidth_string(data.get("upload_mbps", 0))
    if down:
        headers["X-Speed-Limit-Down"] = down
    if up:
        headers["X-Speed-Limit-Up"] = up
    if data.get("servers_tested"):
        headers["X-Speed-Policy-Measured"] = str(data["servers_tested"])
    return headers


POLICY_LEVEL_DEFAULTS: dict[str, int] = {
    "bufferSize": 512,
    "connIdle": 180,
    "uplinkOnly": 2,
    "downlinkOnly": 5,
}


def _brutal_capable(outbound: dict[str, Any]) -> bool:
    """Brutal в Xray работает только для QUIC/Hysteria2 аутбаундов."""
    protocol = str(outbound.get("protocol", "")).lower()
    if protocol in {"hysteria2", "hy2", "quic"}:
        return True
    stream = outbound.get("streamSettings")
    if isinstance(stream, dict) and str(stream.get("network", "")).lower() == "quic":
        return True
    return False


def apply_policy_limits(config: dict[str, Any]) -> dict[str, Any]:
    """Задаёт безопасные policy.levels.0 для публичных узлов, не затирая явные значения."""
    policy = config.get("policy")
    if not isinstance(policy, dict):
        policy = {}
        config["policy"] = policy
    levels = policy.get("levels")
    if not isinstance(levels, dict):
        levels = {}
        policy["levels"] = levels
    level0 = levels.get("0")
    if not isinstance(level0, dict):
        level0 = {}
        levels["0"] = level0
    for key, value in POLICY_LEVEL_DEFAULTS.items():
        level0.setdefault(key, value)
    return config


def apply_speed_limit(config: dict[str, Any], policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Добавляет brutal только в QUIC/Hysteria2 и безопасные policy.levels.0 для всех конфигов."""
    apply_policy_limits(config)
    data = load_policy() if policy is None else policy
    download = bandwidth_string(data.get("download_mbps", 0))
    upload = bandwidth_string(data.get("upload_mbps", 0))
    if not download and not upload:
        return config
    outbounds = config.get("outbounds")
    if not isinstance(outbounds, list):
        return config
    for outbound in outbounds:
        if not isinstance(outbound, dict):
            continue
        if str(outbound.get("tag", "")).lower() in _PASS_THROUGH_TAGS:
            continue
        if str(outbound.get("protocol", "")).lower() in _PASS_THROUGH_PROTOCOLS:
            continue
        if not _brutal_capable(outbound):
            continue
        stream = outbound.get("streamSettings")
        if not isinstance(stream, dict):
            stream = {}
            outbound["streamSettings"] = stream
        finalmask = stream.get("finalmask")
        if not isinstance(finalmask, dict):
            finalmask = {}
            stream["finalmask"] = finalmask
        quic = finalmask.get("quicParams")
        if not isinstance(quic, dict):
            quic = {}
            finalmask["quicParams"] = quic
        if download:
            quic["brutalDown"] = download
        if upload:
            quic["brutalUp"] = upload
        if download or upload:
            quic["congestion"] = "brutal"
    return config


def apply_speed_limit_to_bytes(data: bytes, policy: dict[str, Any] | None = None) -> bytes:
    """Парсит JSON-подписку, применяет лимит и сериализует обратно."""
    try:
        config = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return data
    if not isinstance(config, dict):
        return data
    apply_speed_limit(config, policy)
    return json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8")
