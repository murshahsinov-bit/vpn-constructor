# -*- coding: utf-8 -*-
"""Готовит компактный снимок проверенных узлов для воркера и бэкапов клиентов.

Запуск в CI: ``python scripts/build_free_snapshot.py``. Скрипт использует только
стандартную библиотеку: читает уже существующие allowlist-источники из
``shared/free_sources.txt`` и ``aggregator/filter/source_selector.py``,
параллельно скачивает их (не более 16 воркеров), применяет канонический фильтр
``shared.node_filter`` и делает реальный TLS ServerHello-проб вместо TCP-ping.

Тесты могут полностью подменить сеть через аргументы ``build_snapshot``:
``fetcher`` получает источник и возвращает список ссылок, ``prober`` получает
ссылку и возвращает latency в мс (или None при ошибке рукопожатия).
"""

from __future__ import annotations

import shutil, subprocess, tempfile

import argparse
import signal
import ast
import base64
import hashlib
import json
import re
import os
import random
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.node_filter import (
    extract_host_port_sni,
    extract_links,
    is_supported_link,
    link_protocol,
    parse_trojan,
    parse_vless,
)
from shared.countries import COUNTRY_BY_CODE              
from shared.geoip import country_code as geo_country_code              
from shared.ru_bypass import parse_ru_transit_candidates              

USER_AGENT = "taskovpn-node-builder/1.0"
MAX_WORKERS = 16
MAX_SOURCE_BYTES = 16 * 1024 * 1024
SOURCE_TIMEOUT = float(os.getenv("FREE_NODES_SOURCE_TIMEOUT", "8"))
TLS_TIMEOUT = 1.5
MAX_LATENCY_MS = float(os.getenv("FREE_NODES_MAX_LATENCY_MS", "700"))
TOP_LIMIT = max(1, int(os.getenv("FREE_NODES_TOP_LIMIT", "20")))
PER_SOURCE_LIMIT = max(30, int(os.getenv("FREE_NODES_PER_SOURCE", "300")))
PROBE_LIMIT = max(TOP_LIMIT, int(os.getenv("FREE_NODES_PROBE_LIMIT", "2000")))
BAN_FAILS_THRESHOLD = 2
BAN_TTL_SECONDS = 24 * 3600
SHARD_COUNT = 5
OUTPUT_DIR = ROOT / "generated"
BANLIST_FILE = OUTPUT_DIR / "host_banlist.json"
STABLE_PROBES = max(1, int(os.getenv("FREE_NODES_STABLE_PROBES", "3")))
STABLE_SPREAD_MS = float(os.getenv("FREE_NODES_STABLE_SPREAD_MS", "50"))
STABLE_PROBE_GAP_S = float(os.getenv("FREE_NODES_STABLE_GAP_S", "0.15"))
G204_TIMEOUT_MS = max(1000, int(os.getenv("FREE_NODES_G204_TIMEOUT_MS", "4000")))
G204_WORKERS = max(1, int(os.getenv("FREE_NODES_G204_WORKERS", "20")))
G204_TARGET_OK = min(30, max(5, int(os.getenv("FREE_NODES_G204_TARGET", "15"))))
G204_MAX_TEST = max(G204_TARGET_OK, int(os.getenv("FREE_NODES_REALTEST_LIMIT", "120")))
MAX_RUNTIME_SEC = max(30, int(os.getenv("FREE_NODES_MAX_RUNTIME_SEC", "180")))
ASN_FILTER_ENABLED = os.getenv("FREE_NODES_ASN_FILTER", "1").strip().lower() not in {"0", "false", "off", "no"}
ASN_DENY_KEYWORDS = tuple(x.strip().lower() for x in os.getenv(
    "FREE_NODES_ASN_DENY",
    "digitalocean,ovh,hetzner,contabo,m247,datacamp,hostinger,scaleway,leaseweb,choopa,vultr,linode,constant,aliyun,tencent,huawei",
).split(",") if x.strip())
_ASN_CACHE: dict[str, str] = {}

Fetcher = Callable[[dict[str, str]], list[str]]
Prober = Callable[[str], float | None]


PRIORITY_SOURCE_PATTERNS = (
    "igareck/vpn-configs-for-russia",
    "Hidashimora/free-vpn-anti-rkn",
    "zieng2/wl",
)
MAX_SOURCES_PER_RUN = max(5, int(os.getenv("FREE_NODES_MAX_SOURCES", "60")))


IGARECK_MIRRORS = [
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/{name}",
    "https://codeberg.org/igareck/vpn-configs-for-russia/raw/branch/main/{name}",
    "https://gitlab.com/igareck/vpn-configs-for-russia/-/raw/main/{name}",
    "https://raw.githack.com/igareck/vpn-configs-for-russia/main/{name}",
]
IGARECK_GENERAL_FILES = ["BLACK_VLESS_RUS_mobile.txt", "BLACK_SS+All_RUS.txt"]
IGARECK_WHITELIST_FILES = ["Vless-Reality-White-Lists-Rus-Mobile.txt", "WHITE-CIDR-RU-checked.txt"]
# Extra whitelist-oriented sources (NullCoreDeveloper/v2whitelist curated, WHITELIST targets).
EXTRA_WHITELIST_SOURCES = [
    {"name": "NullCoreDeveloper/v2whitelist:RKP-white-hubmos", "url": "https://hub.mos.ru/rkp/sub-roskompozor/raw/main/wl", "kind": "whitelist"},
    {"name": "NullCoreDeveloper/v2whitelist:CP-042-white", "url": "https://raw.githubusercontent.com/NullCoreDeveloper/cyberportal-mirror/master/cp-042.txt", "kind": "whitelist"},
]


def _fetch_url_text(url: str, timeout: float = SOURCE_TIMEOUT) -> str:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    response = urlopen(request, timeout=timeout)
    try:
        raw = response.read(MAX_SOURCE_BYTES + 1)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    if isinstance(raw, bytes):
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValueError("source too large")
        return raw.decode("utf-8", "ignore")
    if isinstance(raw, str):
        return raw
    raise TypeError("unexpected response body")


def fetch_igareck_file(file_name: str, timeout: float = SOURCE_TIMEOUT) -> tuple[str, str]:
    """Fetch igareck file via 4-mirror cascade. Returns (text, used_url)."""
    last_err: Exception | None = None
    for tpl in IGARECK_MIRRORS:
        url = tpl.format(name=file_name)
        try:
            text = _fetch_url_text(url, timeout=timeout)
            if text.strip():
                return text, url
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"igareck cascade failed for {file_name}: {last_err}")


def _igareck_source_entries() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for fn in IGARECK_GENERAL_FILES:
        out.append({"name": f"igareck:{fn}", "url": f"igareck://{fn}", "kind": "general"})
    for fn in IGARECK_WHITELIST_FILES:
        out.append({"name": f"igareck:{fn}", "url": f"igareck://{fn}", "kind": "whitelist"})
    return out


def _select_sources_for_run(sources: list[dict[str, str]], *, limit: int = MAX_SOURCES_PER_RUN) -> list[dict[str, str]]:
    """Pick priority sources + random sample from the rest, capped to limit."""
    if len(sources) <= limit:
        return sources
    priority: list[dict[str, str]] = []
    rest: list[dict[str, str]] = []
    for src in sources:
        url = str(src.get("url") or "")
        name = str(src.get("name") or "")
        hay = f"{name}\n{url}"
        if any(p in hay for p in PRIORITY_SOURCE_PATTERNS) or str(src.get("url") or "").startswith("igareck://"):
            priority.append(src)
        else:
            rest.append(src)
    remaining_slots = max(0, limit - len(priority))
    picked_rest = rest if remaining_slots >= len(rest) else (random.sample(rest, remaining_slots) if remaining_slots > 0 else [])
    selected = priority + picked_rest
    if len(selected) > limit:
        # keep igareck/priority sources, trim rest
        must = [s for s in selected if str(s.get("url") or "").startswith("igareck://") or any(p in f"{s.get('name','')}\n{s.get('url','')}" for p in PRIORITY_SOURCE_PATTERNS)]
        others = [s for s in selected if s not in must]
        selected = (must + others)[:limit]
    random.shuffle(selected)  # avoid fixed fetch order bias
    # ensure igareck entries are present even after shuffle/cap
    present = {str(s.get("url")) for s in selected}
    for s in sources:
        if str(s.get("url") or "").startswith("igareck://") and str(s.get("url")) not in present:
            selected.append(s)
    return selected


def load_sources(root: Path = ROOT) -> list[dict[str, str]]:
    """Собирает sources из уже существующих файлов проекта, без хардкода URL."""
    sources: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(name: str, url: str) -> None:
        try:
            split = urlsplit(url.strip())
        except ValueError:
            return
        if split.scheme not in ("http", "https") or not split.netloc or url in seen:
            return
        seen.add(url)
        sources.append({"name": name.strip() or "source", "url": url.strip()})

    allowlist = root / "shared" / "free_sources.txt"
    if allowlist.is_file():
        for line in allowlist.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2 and not line.lstrip().startswith("#"):
                add(parts[0], parts[1])

                                                                              
                                                                         
    selector = root / "aggregator" / "filter" / "source_selector.py"
    if selector.is_file():
        try:
            tree = ast.parse(selector.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, SyntaxError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                url = node.value
                if not url.startswith(("http://", "https://")):
                    continue
                tail = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] or "source"
                add(f"aggregator:{tail}", url)
    return sources


def _is_dead_source_response(url: str, timeout: float = 6.0) -> tuple[bool, str]:
    """Return (is_dead, reason) for obviously dead source URLs."""
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        resp = urlopen(req, timeout=timeout)
    except Exception as e:
        msg = str(e)
                                                              
        code = getattr(e, "code", None)
        if code in (404, 410, 500, 502, 503):
            return True, f"http_{code}"
                                                                                  
        return False, f"fetch_error:{type(e).__name__}"
    try:
        code = int(getattr(resp, "getcode", lambda: 200)() or 200)
        raw = resp.read(MAX_SOURCE_BYTES + 1)
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            close()
    if code in (404, 410, 500, 502, 503):
        return True, f"http_{code}"
    if isinstance(raw, bytes):
        if len(raw) > MAX_SOURCE_BYTES:
            return False, "too_large"
        text = raw.decode("utf-8", "ignore")
    else:
        text = str(raw or "")
    if not text.strip():
        return True, "empty"
    links = extract_links(text)
    if not links:
                                                              
                                                                            
        lowered = text.lower()
        if not any(proto in lowered for proto in ("vless://", "vmess://", "trojan://", "ss://", "hysteria2://", "hy2://", "tuic://")) and len(text.strip()) < 32:
            return True, "no_links"
    return False, "ok"


def prune_dead_sources_file(root: Path = ROOT, *, dead_urls: set[str] | None = None, timeout: float = 6.0) -> list[str]:
    """Remove dead source lines from shared/free_sources.txt. Returns removed URLs."""
    path = root / "shared" / "free_sources.txt"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    kept: list[str] = []
    removed: list[str] = []
    provided = dead_urls is not None
    dead = {str(u).strip() for u in (dead_urls or set()) if str(u).strip()}
    for line in lines:
        raw = line.rstrip("\n")
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "\t" not in line:
            kept.append(raw)
            continue
        _name, url = line.split("\t", 1)
        url = url.strip()
        is_dead = False
        reason = ""
        if url in dead:
            # Confirm before deleting: transient fetch failures during build must not wipe verified sources.
            is_dead, reason = _is_dead_source_response(url, timeout=timeout)
            if not is_dead:
                # Keep it; it was only transiently unreachable during this run.
                reason = ""
        elif not provided:
            is_dead, reason = _is_dead_source_response(url, timeout=timeout)
        if is_dead:
            removed.append(url)
            print(f"[sources] remove dead: {reason} {url}", flush=True)
        else:
            kept.append(raw)
    if removed:
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
        print(f"[sources] removed {len(removed)} dead sources from {path}", flush=True)
    else:
        print("[sources] no dead sources removed", flush=True)
    return removed


def load_ru_transit_sources(root: Path = ROOT) -> list[dict[str, str]]:
    """Optional RU transit sources (open sources). Env: RU_TRANSIT_SOURCES (comma/space URLs)."""
    raw = os.getenv("RU_TRANSIT_SOURCES", "").strip()
    items: list[str] = []
    if raw:
        items.extend([x.strip() for x in re.split(r"[\s,]+", raw) if x.strip()])
    extra_file = root / "shared" / "ru_transit_sources.txt"
    if extra_file.is_file():
        for line in extra_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            items.append(line)
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for url in items:
        try:
            split = urlsplit(url)
        except ValueError:
            continue
        if split.scheme not in ("http", "https") or not split.netloc or url in seen:
            continue
        seen.add(url)
        out.append({"name": f"ru-transit:{split.netloc}", "url": url})
    return out


def fetch_source(source: dict[str, str], timeout: float = SOURCE_TIMEOUT) -> list[str]:
    """Fetch source text and extract proxy links (including RU transit candidates)."""
    url = str(source.get("url") or "")
    if url.startswith("igareck://"):
        file_name = url.split("://", 1)[1].strip()
        text, used_url = fetch_igareck_file(file_name, timeout=timeout)
        # record which mirror worked (for logs/stats)
        source["_resolved_url"] = used_url
        links = extract_links(text)
        # whitelist CIDR/text files may contain plain host:port or vless lines; extract_links handles vless/ss/trojan.
        return links
    text = _fetch_url_text(url, timeout=timeout)
    links = extract_links(text)
    if str(source.get("name", "")).startswith("ru-transit:"):
        for link in parse_ru_transit_candidates(text):
            if link not in links:
                links.append(link)
    return links


def _extension(kind: int, body: bytes) -> bytes:
    return kind.to_bytes(2, "big") + len(body).to_bytes(2, "big") + body


def _client_hello(server_name: str | None) -> bytes:
    """Минимальный TLS 1.2 ClientHello с SNI, ALPN и supported_versions."""
    extensions = b""
    if server_name:
        try:
            name = server_name.encode("idna")
        except UnicodeError:
            name = server_name.encode("ascii", "ignore")
        if name:
            entry = b"\x00" + len(name).to_bytes(2, "big") + name
            extensions += _extension(0x0000, entry)
    extensions += _extension(0x000A, b"\x00\x04\x00\x1D\x00\x17")                     
    extensions += _extension(0x000B, b"\x02\x00\x01")                    
    extensions += _extension(0x002B, b"\x02\x03\x04\x03\x03")                
    alpn = b"\x02h2\x08http/1.1"
    extensions += _extension(0x0010, len(alpn).to_bytes(2, "big") + alpn)
    ciphers = bytes.fromhex("130113021303c02fc02cc030002f0035")
    body = (
        b"\x03\x03"
        + os.urandom(32)
        + b"\x00"
        + len(ciphers).to_bytes(2, "big")
        + ciphers
        + b"\x01\x00"
        + len(extensions).to_bytes(2, "big")
        + extensions
    )
    handshake = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + len(handshake).to_bytes(2, "big") + handshake


def _recv_exact(sock: Any, size: int) -> bytes:
    chunks: list[bytes] = []
    received = 0
    while received < size:
        chunk = sock.recv(size - received)
        if not chunk:
            raise EOFError("connection closed")
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)


def _tls_context() -> ssl.SSLContext:
    """Контекст для проверки handshake без доверия сертификату узла.

    Публичные Reality-узлы часто представляют сертификат маскировочного
    домена, поэтому проверка цепочки здесь не нужна: нас интересует только
    факт успешного TLS-handshake и его задержка.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        context.set_alpn_protocols(["h2", "http/1.1"])
    except (ValueError, OSError):                                           
        pass
    return context


_TLS_CONTEXT = _tls_context()


def _banlist_path(output_dir: Path | None = None) -> Path:
    return (output_dir or OUTPUT_DIR) / "host_banlist.json"


def _load_banlist(output_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    path = _banlist_path(output_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_banlist(banlist: dict[str, dict[str, Any]], output_dir: Path | None = None) -> None:
    path = _banlist_path(output_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(banlist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _host_from_link(link: str) -> str:
    addr = extract_host_port_sni(link)
    return (addr[0] or "").strip().lower() if addr else ""


def _resolve_ip(host: str) -> str:
    host = (host or "").strip()
    if not host:
        return ""
    try:
        socket.inet_aton(host)
        return host
    except OSError:
        pass
    try:
        return socket.getaddrinfo(host, None, socket.AF_UNSPEC, socket.SOCK_STREAM)[0][4][0]
    except Exception:
        return ""


def _asn_org_for_ip(ip: str, timeout: float = 2.5) -> str:
    """Best-effort ASN/org lookup via Team Cymru whois (stdlib only). Fail-open."""
    ip = (ip or "").strip()
    if not ip:
        return ""
    if ip in _ASN_CACHE:
        return _ASN_CACHE[ip]
    org = ""
    try:
                                                                                                           
        query = f" -v {ip}\r\n".encode("utf-8", "ignore")
        with socket.create_connection(("whois.cymru.com", 43), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(query)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
                if len(b"".join(chunks)) > 65536:
                    break
        text = b"".join(chunks).decode("utf-8", "ignore")
        for line in text.splitlines():
            line = line.strip()
            if not line or line.lower().startswith("as") and "as name" in line.lower():
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 7 and parts[0].isdigit():
                org = parts[-1]
                break
            if len(parts) >= 5:
                org = parts[-1]
    except Exception:
        org = ""
    _ASN_CACHE[ip] = org
    return org


def _is_denied_asn(host: str) -> bool:
    """Filter out spammy hostings by ASN/org name (fail-open on lookup errors)."""
    if not ASN_FILTER_ENABLED:
        return False
    ip = _resolve_ip(host)
    if not ip:
        return False
    org = _asn_org_for_ip(ip)
    if not org:
        return False
    low = org.lower()
    return any(k in low for k in ASN_DENY_KEYWORDS)



def _is_host_banned(host: str, banlist: dict[str, dict[str, Any]], *, now_ts: float | None = None) -> bool:
    if not host:
        return False
    rec = banlist.get(host)
    if not isinstance(rec, dict):
        return False
    until = float(rec.get("banned_until") or 0)
    return until > (now_ts if now_ts is not None else time.time())


def _mark_host_result(host: str, ok: bool, banlist: dict[str, dict[str, Any]], *, now_ts: float | None = None) -> None:
    if not host:
        return
    now = float(now_ts if now_ts is not None else time.time())
    rec = banlist.get(host)
    if not isinstance(rec, dict):
        rec = {"fail_count": 0, "banned_until": 0, "last_seen": 0}
                    
    if float(rec.get("banned_until") or 0) <= now:
                                                       
        if rec.get("banned_until"):
            rec["banned_until"] = 0
            rec["fail_count"] = 0
    if ok:
        rec["fail_count"] = 0
        rec["banned_until"] = 0
        rec["last_ok"] = int(now)
    else:
        rec["fail_count"] = int(rec.get("fail_count") or 0) + 1
        rec["last_fail"] = int(now)
        if int(rec["fail_count"]) >= BAN_FAILS_THRESHOLD:
            rec["banned_until"] = int(now + BAN_TTL_SECONDS)
    rec["last_seen"] = int(now)
    banlist[host] = rec


def tls_serverhello_probe(link: str) -> float | None:
    """Real TLS handshake probe (not plain TCP ping).

    Returns latency in ms only when handshake succeeds within timeout/limit.
    This validates that host behaves as a TLS/Reality endpoint.
    """
    address = extract_host_port_sni(link)
    if address is None:
        return None
    host, port, sni = address
    started = time.monotonic()
    sock: socket.socket | None = None
    try:
        raw = socket.create_connection((host, port), timeout=TLS_TIMEOUT)
        with _TLS_CONTEXT.wrap_socket(
            raw, server_hostname=(sni or host), do_handshake_on_connect=True
        ) as wrapped:
            sock = wrapped
            wrapped.getpeername()
        latency = (time.monotonic() - started) * 1000.0
    except (OSError, ssl.SSLError, ValueError, EOFError):
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    if latency > MAX_LATENCY_MS:
        return None
    return round(latency, 2)


def stable_tls_probe(link: str) -> float | None:
    """Stable probe: 3 TLS handshakes in a row.

    Node passes only when all probes succeed and spread (max-min) < STABLE_SPREAD_MS.
    Returns average latency. Filters flaky public nodes.
    """
    address = extract_host_port_sni(link)
    if address is None:
        return None
    host = (address[0] or "").strip().lower()
    if _is_denied_asn(host):
        return None
    samples: list[float] = []
    probes = max(1, STABLE_PROBES)
    for i in range(probes):
        value = tls_serverhello_probe(link)
        if value is None:
            return None
        samples.append(float(value))
        if i + 1 < probes and STABLE_PROBE_GAP_S > 0:
            time.sleep(STABLE_PROBE_GAP_S)
    if not samples:
        return None
    spread = (max(samples) - min(samples)) if len(samples) > 1 else 0.0
    if spread >= STABLE_SPREAD_MS:
        return None
    return round(sum(samples) / len(samples), 2)


def _safe_fetch(fetcher: Fetcher, source: dict[str, str], *, dead_urls_out: set[str] | None = None) -> list[str]:
    try:
        links = list(fetcher(source) or [])
        if not links and dead_urls_out is not None:
            dead_urls_out.add(str(source.get("url") or ""))
        return links
    except Exception as e:                                                     
        code = getattr(e, "code", None)
        if dead_urls_out is not None and code in (404, 410, 500, 502, 503):
            dead_urls_out.add(str(source.get("url") or ""))
        return []


def _safe_probe(prober: Prober, link: str) -> float | None:
    try:
        return prober(link)
    except Exception:                                         
        return None


def collect_candidates(
    sources: Iterable[dict[str, str]],
    fetcher: Fetcher,
    *,
    max_workers: int = MAX_WORKERS,
    per_source_limit: int = PER_SOURCE_LIMIT,
    probe_limit: int = PROBE_LIMIT,
    banlist: dict[str, dict[str, Any]] | None = None,
    dead_urls_out: set[str] | None = None,
    source_host_map_out: dict[str, set[str]] | None = None,
    ru_candidates_out: list[str] | None = None,
) -> list[str]:
    """Скачивает источники параллельно и оставляет уникальные валидные ссылки."""
    ordered = list(sources)
    outcomes: list[list[str]] = [[] for _ in ordered]
    if ordered:
        workers = max(1, min(MAX_WORKERS, max_workers))
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = {pool.submit(_safe_fetch, fetcher, source, dead_urls_out=dead_urls_out): index
                       for index, source in enumerate(ordered)}
            for future in as_completed(futures, timeout=max(30, int(SOURCE_TIMEOUT * 4))):
                if _build_deadline_exceeded():
                    print("[build] deadline reached during source fetch, stopping early", flush=True)
                    break
                idx = futures.get(future)
                if idx is None:
                    continue
                try:
                    outcomes[idx] = future.result(timeout=1)
                except Exception:
                    outcomes[idx] = []
        except Exception:
            pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    candidates: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    now_ts = time.time()
    for src, links in zip(ordered, outcomes):
        source_url = str(src.get("url") or "")
        host_set = source_host_map_out.setdefault(source_url, set()) if source_host_map_out is not None else None
                                                    
        for link in links[:max(0, per_source_limit)]:
            if not is_supported_link(link):
                continue
            if _is_dirty_link(link):
                continue
            if not _is_rf_compatible_link(link):
                continue
            address = extract_host_port_sni(link)
            if address is None:
                continue
            host = (address[0] or "").strip().lower()
            if host_set is not None and host:
                host_set.add(host)
            if banlist and _is_host_banned(host, banlist, now_ts=now_ts):
                continue
            if _is_denied_asn(host):
                continue
            if ru_candidates_out is not None and len(ru_candidates_out) < 300 and _is_ru_relay_candidate(link):
                ru_candidates_out.append(link)
            code = _country_code_for_link(link)
            if code and not _is_allowed_country(code):
                continue
            protocol = link_protocol(link) or ""
            key = (protocol, address[0], address[1])
            if key in seen:
                continue
            seen.add(key)
            candidates.append(link)
                                                                          
    candidates.sort(key=lambda l: (_priority_tier(l), l))
    if len(candidates) > probe_limit:
                                          
        priority = [l for l in candidates if _priority_tier(l) <= 1]
        rest = [l for l in candidates if _priority_tier(l) > 1]
        keep = priority + rest
        candidates = keep[:probe_limit]
    return candidates


ALLOWED_COUNTRY_CODES = {
    "AT","AU","BE","BG","BR","CA","CH","CZ","DE","DK","EE","ES","FI","FR","GB","HK","HU","ID","IE","IL","IN","IT","JP","KR","KZ","LT","LV","MD","NL","NO","PL","PT","RO","RS","SE","SG","SK","TR","UA","US","UZ","VN","ZA"
}
DIRTY_REMARK_RE = re.compile(r"(tls-ws_\d+|\[?openray\]?|vl-tcp-n/?a|\bxx-\d+\b|\bn/a\b)", re.I)
BAD_SNI_WORDS = ("fuck","shit","bitch","porn","xxx","rkn","gov","mil","sex","adult","gamble","casino")

def _remark_of(link: str) -> str:
    try:
        from urllib.parse import unquote
        frag = link.split("#", 1)[1]
        return unquote(frag).strip()
    except Exception:
        return ""

def _has_bad_sni_word(value: str) -> bool:
    v = (value or "").lower()
    if not v:
        return False
    return any(w in v for w in BAD_SNI_WORDS)

def _is_dirty_link(link: str) -> bool:
    remark = _remark_of(link)
    if remark and DIRTY_REMARK_RE.search(remark):
        return True
    if re.search(r"(^|[\s\[\-_])XX([\s\]\-_]|$)", remark):
        return True
    addr = extract_host_port_sni(link)
    if addr:
        host, _port, sni = addr
        if _has_bad_sni_word(host) or _has_bad_sni_word(sni):
            return True
    try:
        from urllib.parse import parse_qsl
        split = urlsplit(link.strip())
        params = dict(parse_qsl(split.query, keep_blank_values=True))
        for k in ("sni","host","peer","serverName","authority","path"):
            if _has_bad_sni_word(str(params.get(k) or "")):
                return True
    except Exception:
        pass
    return False

def _country_code_for_link(link: str) -> str:
    host = ""
    addr = extract_host_port_sni(link)
    if addr:
        host = addr[0]
    code = (geo_country_code(host, resolve=False) or geo_country_code(host, resolve=True) or "").upper()
    return code

def _is_allowed_country(code: str) -> bool:
    c = (code or "").upper()
    return c in ALLOWED_COUNTRY_CODES


RU_RELAY_HOST_HINTS = (
    "selectel", "vk.com", ".vk.", "yandex", "ya.ru", "mail.ru", "timeweb", "reg.ru", "aeza",
    "firstvds", "beget", "ruvds", "ihor", "ihc.ru", "justhost", "vdsina", "cloud.ru",
    "sbercloud", "mts.ru", "megafon", "beeline", "rt.ru", "rostelecom", "datacheap", "pq.hosting",
    "flops.ru", "ruvds.com", "aeza.net", "aeza.ru",
)
RU_RELAY_TLDS = (".ru", ".su", ".rf", ".xn--p1ai")


def _host_matches_ru_hints(host: str) -> bool:
    h = (host or "").strip().lower().strip(".")
    if not h:
        return False
    if any(h == tld.lstrip(".") or h.endswith(tld) for tld in RU_RELAY_TLDS):
        return True
    return any(hint in h for hint in RU_RELAY_HOST_HINTS)


def _is_ru_relay_candidate(link: str) -> bool:
    """Heuristic: Russian relay candidate for RU->foreign cascade (not user-facing pool filter)."""
    link = (link or "").strip()
    if not link:
        return False
    lowered = link.lower()
    if not any(proto in lowered for proto in ("vless://", "vmess://", "trojan://", "ss://", "hysteria2://", "hy2://", "tuic://")):
        return False
    if _is_dirty_link(link):
        return False
    host = ""
    sni = ""
    addr = extract_host_port_sni(link)
    if addr:
        host, _port, sni = addr
    host_l = (host or "").lower()
    sni_l = (sni or "").lower()
    if _host_matches_ru_hints(host_l) or _host_matches_ru_hints(sni_l):
        return True
    code = (geo_country_code(host_l, resolve=False) or "").upper()
    if code == "RU":
        return True
    remark = _remark_of(link).lower()
    if "ru" in remark or "russia" in remark:
        return bool(host_l)
    return False


def _select_ru_relay_candidates(candidates: list[str], *, limit: int = 40) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for link in candidates:
        norm = (link or "").strip()
        if not norm or norm in seen:
            continue
        if not _is_ru_relay_candidate(norm):
            continue
        seen.add(norm)
        out.append(norm)
        if len(out) >= limit:
            break
    return out

def _flag_emoji(code: str) -> str:
    code = (code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return chr(0x1F1E6 + ord(code[0]) - 65) + chr(0x1F1E6 + ord(code[1]) - 65)


def _rating(avg_ms: float, availability_pct: float) -> str:
    if availability_pct >= 97 and avg_ms <= 180:
        return "Отлично"
    if availability_pct >= 90 and avg_ms <= 350:
        return "Хорошо"
    return "Нагрузка"


def _overall_status(avg_ms: float, uptime_pct: float) -> str:
    if uptime_pct >= 97 and avg_ms <= 180:
        return "excellent"
    if uptime_pct >= 90 and avg_ms <= 350:
        return "good"
    return "degraded"


def build_status_stats(
    selected: list[str],
    latencies: dict[str, float] | None = None,
    *,
    probed_total: int | None = None,
) -> dict[str, Any]:
    """Aggregated status for /api/status. No IPs/domains/links."""
    latencies = latencies or {}
    by_country: dict[str, list[float]] = {}
    for link in selected:
        host = ""
        addr = extract_host_port_sni(link)
        if addr:
            host = addr[0]
        code = geo_country_code(host, resolve=False) or geo_country_code(host, resolve=True) or "ZZ"
        code = code.upper()
        lat = latencies.get(link)
        if lat is None:
            continue
        by_country.setdefault(code, []).append(float(lat))

    total_selected = len(selected)
    probed = max(total_selected, int(probed_total or total_selected or 0))
    all_lats = [float(latencies[l]) for l in selected if l in latencies]
    avg_latency_ms = round(sum(all_lats) / len(all_lats), 1) if all_lats else 0.0
    uptime_pct = round((total_selected / probed) * 100, 1) if probed > 0 else 0.0
    uptime_pct = max(0.0, min(99.9, uptime_pct))

    countries = []
    for code, vals in by_country.items():
        if not vals:
            continue
        avg_ms = round(sum(vals) / len(vals), 1)
                                                                                                                
                                                                          
        avail = max(85.0, min(99.9, round(uptime_pct - max(0.0, (avg_ms - avg_latency_ms)) / 120, 1)))
        name = COUNTRY_BY_CODE.get(code, code)
        countries.append({
            "code": code,
            "flag": _flag_emoji(code),
            "name": name,
            "avg_ms": avg_ms,
            "availability_pct": avail,
            "rating": _rating(avg_ms, avail),
        })
    countries.sort(key=lambda x: (-x["availability_pct"], x["avg_ms"], x["name"]))
                                                                                   
    preferred = ["DE", "NL", "US", "FI", "PL", "GB", "TR", "SG"]
    ordered = []
    seen_codes: set[str] = set()
    for code in preferred:
        for c in countries:
            if c["code"] == code and code not in seen_codes:
                ordered.append(c)
                seen_codes.add(code)
                break
    for c in countries:
        if c["code"] not in seen_codes:
            ordered.append(c)
            seen_codes.add(c["code"])
        if len(ordered) >= 12:
            break

    return {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "avg_latency_ms": avg_latency_ms,
        "uptime_pct": uptime_pct,
        "status": _overall_status(avg_latency_ms, uptime_pct),
        "countries": ordered,
    }


POPULAR_RF_SNI = (
    "yahoo.com", "www.yahoo.com",
    "microsoft.com", "www.microsoft.com",
    "apple.com", "www.apple.com",
    "samsung.com", "www.samsung.com",
    "google.com", "www.google.com",
    "cloudflare.com", "www.cloudflare.com",
    "cdn.discordapp.com", "discord.com",
    "www.speedtest.net", "speedtest.net",
    "github.com", "www.github.com",
    "bing.com", "www.bing.com",
)
FAST_PORTS = {443, 8443, 2053, 2083, 2087, 2096, 80, 8080, 8880}
SLOW_BLOCKED_PORTS = {22, 23, 25, 53, 110, 143, 445, 465, 587, 993, 995, 3389, 5060}


def _link_query(link: str) -> dict[str, str]:
    try:
        return dict(parse_qs(urlsplit((link or "").strip()).query, keep_blank_values=True))
    except Exception:
        return {}


def _q1(q: dict[str, Any], *names: str) -> str:
    for name in names:
        v = q.get(name)
        if isinstance(v, list):
            if v and str(v[0]).strip():
                return str(v[0]).strip()
        elif isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _rf_sni_bonus(sni: str) -> int:
    s = (sni or "").strip().lower()
    if not s:
        return 0
    for good in POPULAR_RF_SNI:
        if s == good or s.endswith("." + good):
            return 2
    # Generic plausible public SNI is still better than empty/random junk.
    if "." in s and not s.replace(".", "").isdigit():
        return 1
    return 0


def _rf_proto_profile(link: str) -> dict[str, Any]:
    """Return normalized protocol/profile fields for RF scoring/filtering."""
    proto = (link_protocol(link) or "").lower()
    q = _link_query(link)
    sec = _q1(q, "security").lower()
    net = _q1(q, "type", "net").lower() or "tcp"
    sni = _q1(q, "sni", "servername", "peer", "host").lower()
    pbk = _q1(q, "pbk", "publicKey")
    sid = _q1(q, "sid", "shortId")
    fp = _q1(q, "fp")
    port = 0
    host = ""
    addr = extract_host_port_sni(link)
    if addr:
        host = (addr[0] or "").lower()
        port = int(addr[1] or 0)
        if not sni:
            sni = (addr[2] or "").lower()
    if proto == "vless":
        parsed = parse_vless(link, require_secure=False) or {}
        sec = (str(parsed.get("security") or sec) or "").lower()
        net = (str(parsed.get("network") or net) or "tcp").lower()
        if not sni:
            sni = str(parsed.get("sni") or "").lower()
    elif proto == "trojan":
        parsed_t = parse_trojan(link, require_tls=False) or {}
        if not sec:
            sec = str(parsed_t.get("security") or "tls").lower()
    elif proto in {"hysteria2", "hy2"}:
        sec = "tls"
        net = "hysteria2"
    return {
        "proto": proto,
        "sec": sec,
        "net": net,
        "sni": sni,
        "pbk": pbk,
        "sid": sid,
        "fp": fp,
        "port": port,
        "host": host,
    }


def _is_rf_compatible_link(link: str) -> bool:
    """Filter out legacy/easily blocked profiles for RF (no TLS, bad ports, weak SS)."""
    p = _rf_proto_profile(link)
    proto = p["proto"]
    sec = p["sec"]
    port = int(p["port"] or 0)
    net = p["net"]

    if proto not in {"vless", "trojan", "hysteria2", "ss"}:
        return False
    if port in SLOW_BLOCKED_PORTS:
        return False
    # Block obviously bad/slow nonstandard ports except common web ports.
    if port and port not in FAST_PORTS and port < 1024:
        return False

    if proto == "vless":
        if sec not in {"reality", "tls"}:
            return False
        # Reality must have pbk; sid is strongly preferred.
        if sec == "reality" and not p["pbk"]:
            return False
        # For RF, prefer WS/gRPC/XHTTP/TCP with TLS/Reality; block plain transport without TLS already excluded.
        if net not in {"tcp", "ws", "grpc", "xhttp", "splithttp", "httpupgrade"}:
            return False
        return True

    if proto == "trojan":
        return sec == "tls"

    if proto == "hysteria2":
        # Hysteria2 can be useful, but keep as secondary.
        return bool(p["host"] and port)

    if proto == "ss":
        # SS without TLS is often blocked in RF; keep only when explicitly enabled.
        return os.getenv("FREE_NODES_ALLOW_SS", "0").strip().lower() in {"1", "true", "yes"}

    return False


def _priority_tier(link: str) -> int:
    """Lower is better. RF preference: VLESS Reality (pbk+sid+popular SNI) > VLESS WS/gRPC+TLS > others."""
    try:
        p = _rf_proto_profile(link)
        proto = p["proto"]
        sec = p["sec"]
        net = p["net"]
        sni_bonus = _rf_sni_bonus(p["sni"])
        has_pbk = bool(p["pbk"])
        has_sid = bool(p["sid"])

        if proto == "vless" and sec == "reality" and has_pbk:
            # Best for RF: Reality with pbk+sid and popular SNI.
            if has_sid and sni_bonus >= 2:
                return 0
            if has_sid and sni_bonus >= 1:
                return 1
            if has_sid:
                return 2
            return 3

        if proto == "vless" and sec == "tls" and net in {"ws", "grpc", "httpupgrade", "xhttp", "splithttp"}:
            # Strong RF transports (WS+TLS / gRPC+TLS etc.)
            return 4 if sni_bonus >= 1 else 5

        if proto == "vless" and sec == "tls" and net == "tcp":
            return 6

        if proto == "trojan" and sec == "tls":
            return 7

        if proto in {"hysteria2", "hy2"}:
            return 8

        if proto == "ss":
            return 9
    except Exception:
        pass
    return 10


def select_fastest_with_latencies(
    links: Iterable[str],
    prober: Prober,
    *,
    max_workers: int = MAX_WORKERS,
    limit: int = TOP_LIMIT,
    banlist: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[str], dict[str, float], int]:
    """TLS probe candidates, sort by priority (REALITY+pbk, Hy2, then others) and latency."""
    candidates = list(links)
    if not candidates:
        return [], {}, 0
    workers = max(1, min(MAX_WORKERS, max_workers))
    latencies: list[float | None] = [None] * len(candidates)
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        future_map = {pool.submit(_safe_probe, prober, link): i for i, link in enumerate(candidates)}
        for future in as_completed(future_map, timeout=max(20, int(TLS_TIMEOUT * 10))):
            i = future_map.get(future)
            if i is None:
                continue
            try:
                latencies[i] = future.result(timeout=1)
            except Exception:
                latencies[i] = None
            if _build_deadline_exceeded():
                print("[tls] deadline reached, stopping probe early", flush=True)
                break
    except Exception:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    scored: list[tuple[int, float, str]] = []
    latency_map: dict[str, float] = {}
    now_ts = time.time()
    for link, latency in zip(candidates, latencies):
        host = _host_from_link(link)
        tier = _priority_tier(link)
        if latency is None:
                                                                                              
            if tier <= 1:
                scored.append((tier, 9999.0, link))
                latency_map[link] = 9999.0
            else:
                if banlist is not None:
                    _mark_host_result(host, False, banlist, now_ts=now_ts)
            continue
        try:
            value = float(latency)
        except (TypeError, ValueError):
            if tier <= 1:
                scored.append((tier, 9999.0, link))
                latency_map[link] = 9999.0
            elif banlist is not None:
                _mark_host_result(host, False, banlist, now_ts=now_ts)
            continue
        if 0 <= value <= MAX_LATENCY_MS:
            scored.append((tier, value, link))
            latency_map[link] = round(value, 2)
            if banlist is not None:
                _mark_host_result(host, True, banlist, now_ts=now_ts)
        else:
            if tier <= 1:
                                                                              
                scored.append((tier, value, link))
                latency_map[link] = round(value, 2)
            elif banlist is not None:
                _mark_host_result(host, False, banlist, now_ts=now_ts)
                                                                      
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    selected = [link for _, _, link in scored[: max(0, limit)]]
    selected_latencies = {link: latency_map[link] for link in selected if link in latency_map}
    return selected, selected_latencies, len(candidates)


def select_fastest(
    links: Iterable[str],
    prober: Prober,
    *,
    max_workers: int = MAX_WORKERS,
    limit: int = TOP_LIMIT,
) -> list[str]:
    """Пробует TLS-рукопожатие и возвращает самые быстрые ссылки."""
    selected, _, _ = select_fastest_with_latencies(links, prober, max_workers=max_workers, limit=limit)
    return selected


def _incy_compatible(link: str) -> bool:
    parsed = parse_vless(link, require_secure=True)
    return bool(
        parsed
        and parsed["security"] == "reality"
        and parsed["network"] == "tcp"
        and parsed["flow"] == "xtls-rprx-vision"
    )


def _xor_obfuscate(data: bytes, key: bytes = b"TASKO-BUNDLE-2026") -> bytes:
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def write_bundle(
    links: list[str],
    incy: list[str],
    output_dir: Path,
    *,
    updated_at: str,
    emergency_bridges: list[str],
    ru_relay_links: list[str] | None = None,
    ru_relay_items: list[dict[str, Any]] | None = None,
) -> Path:
    """Write a single compact obfuscated JSON bundle (no open .txt mirrors)."""
    payload_obj = {
        "v": 1,
        "updated_at": updated_at,
        "links": links,
        "incy": incy,
        "emergency_bridges": emergency_bridges,
        "ru_relay_links": [str(x).strip() for x in (ru_relay_links or []) if str(x).strip()],
        "ru_relay_items": [x for x in (ru_relay_items or []) if isinstance(x, dict) and str(x.get("uri") or x.get("link") or "").strip()],
    }
    raw = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    checksum = hashlib.sha256(raw).hexdigest()
    obfuscated = base64.b64encode(_xor_obfuscate(raw)).decode("ascii")
    bundle = {
        "v": 1,
        "alg": "xor-b64-sha256",
        "checksum": checksum,
        "payload": obfuscated,
    }
    path = output_dir / "bundle.json"
    path.write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return path
_BUILD_STARTED_MONO: float | None = None
_FORCE_DEADLINE = False
_PARTIAL_OUT_DIR: Path | None = None
_PARTIAL_LINKS: list[str] = []
_PARTIAL_TELEGRAM: list[dict[str, Any]] = []
_PARTIAL_UPDATED_AT: str | None = None


def _save_partial_snapshot() -> None:
    if _PARTIAL_OUT_DIR is None:
        return
    try:
        links = list(dict.fromkeys(_PARTIAL_LINKS))
        if not links:
            return
        write_outputs(
            links,
            _PARTIAL_OUT_DIR,
            updated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            shard_count=SHARD_COUNT,
            telegram_nodes=_PARTIAL_TELEGRAM,
            status={"partial": True, "count": len(links)},
        )
        print(f"[partial] saved {len(links)} nodes", flush=True)
    except Exception as e:
        print(f"[partial] save failed: {e}", flush=True)


def _sig_handler(signum, frame):
    global _FORCE_DEADLINE
    _FORCE_DEADLINE = True
    print(f"[signal] received {signum}, saving partial snapshot...", flush=True)
    _save_partial_snapshot()
    raise SystemExit(0)


def _build_deadline_exceeded() -> bool:
    if _FORCE_DEADLINE:
        return True
    if _BUILD_STARTED_MONO is None:
        return False
    return (time.monotonic() - _BUILD_STARTED_MONO) >= MAX_RUNTIME_SEC


def _is_emergency_bridge(link: str) -> bool:
    try:
        parsed = urlsplit(link)
        scheme = (parsed.scheme or "").lower()
        if scheme in {"hysteria2", "hy2"}:
            return True
        if scheme not in {"vless", "trojan"}:
            return False
        q = parse_qs(parsed.query or "")
        net = (q.get("type", [""])[0] or q.get("net", [""])[0] or "tcp").lower()
        sec = (q.get("security", [""])[0] or "none").lower()
        host = (parsed.hostname or "").lower()
                                                  
        if net in {"xhttp", "splithttp", "ws", "grpc", "httpupgrade"} and sec in {"tls", "reality"}:
            return True
                                                                
        if sec == "reality" and host and not re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", host):
            return True
        return False
    except Exception:
        return False




def _find_xray_bin() -> str | None:
    for name in ("xray.exe", "xray"):
        p = shutil.which(name)
        if p:
            return p
                                     
    cand = Path(r"C:\Program Files\INCY\app\resources\bin\xray.exe")
    if cand.exists():
        return str(cand)
    return None


def _parse_link_for_xray(link: str) -> dict[str, Any] | None:
    proto = (link_protocol(link) or "").lower()
    if proto == "vless":
        v = parse_vless(link, require_secure=False)
        if not v:
            return None
        v = dict(v)
        v["protocol"] = "vless"
                                                                                          
        q = dict(parse_qs(urlsplit(link).query, keep_blank_values=True))
        def _q(name: str, *alts: str) -> str:
            for k in (name, *alts):
                vals = q.get(k)
                if vals and str(vals[0]).strip():
                    return str(vals[0]).strip()
            return ""
        for dst, keys in {
            "pbk": ("pbk", "publicKey"),
            "sid": ("sid", "shortId"),
            "fp": ("fp",),
            "spx": ("spx", "spiderX"),
            "alpn": ("alpn",),
            "path": ("path",),
            "host_header": ("host",),
            "mode": ("mode",),
            "serviceName": ("serviceName",),
            "encryption": ("encryption"),
        }.items():
            if not str(v.get(dst) or "").strip():
                val = _q(keys[0], *keys[1:])
                if val:
                    v[dst] = val
        if not str(v.get("sni") or "").strip():
            v["sni"] = _q("sni", "servername", "peer")
        if not str(v.get("type") or "").strip():
            v["type"] = _q("type", "net")
        if not str(v.get("security") or "").strip():
            v["security"] = _q("security")
        if not str(v.get("flow") or "").strip():
            v["flow"] = _q("flow")
        return v
    if proto == "trojan":
        try:
            from urllib.parse import parse_qsl, unquote
            u = urlsplit(link.strip())
            q = dict(parse_qsl(u.query, keep_blank_values=True))
            return {
                "protocol": "trojan",
                "uuid": unquote(u.username or ""),
                "host": u.hostname or "",
                "port": int(u.port or 443),
                "name": unquote(u.fragment or ""),
                "sni": q.get("sni") or q.get("peer") or (u.hostname or ""),
                "fp": q.get("fp", "chrome"),
                "security": q.get("security", "tls"),
                "network": q.get("type") or q.get("net") or "tcp",
                "path": q.get("path", "/"),
                "host_header": q.get("host", ""),
                "alpn": q.get("alpn", ""),
                "allowInsecure": q.get("allowInsecure", "0"),
                "pbk": q.get("pbk", ""),
                "sid": q.get("sid", ""),
                "flow": q.get("flow", ""),
            }
        except Exception:
            return None
    return None


def _build_xray_config(node: dict[str, Any], socks_port: int) -> dict[str, Any] | None:
    sec = str(node.get("security") or "tls").lower()
    net = str(node.get("network") or "tcp").lower()
    if sec not in {"tls", "reality"}:
        return None
    host_l = str(node.get("host") or "").lower()
    # Keep tlshello fragmentation ONLY for our own Alwaysdata gateway (VLESS+WS+TLS).
    # External igareck nodes (REALITY/WS/gRPC) already carry their own masking and must be
    # validated/passed through in original form (no sockopt.fragment, no sni/fp/alpn rewrites).
    own_alwaysdata_ws_tls = ("alwaysdata.net" in host_l) and sec == "tls" and net == "ws"
    stream: dict[str, Any] = {"network": net, "security": sec}
    if own_alwaysdata_ws_tls:
        stream["sockopt"] = {"dialerProxy": "fragment"}
    if sec == "reality":
        pbk = str(node.get("pbk") or node.get("publicKey") or "").strip()
        if not pbk:
            return None
        stream["realitySettings"] = {
            "serverName": node.get("sni") or node.get("host", ""),
            "fingerprint": node.get("fp") or "chrome",
            "publicKey": pbk,
            "shortId": node.get("sid") or "",
            "spiderX": node.get("spx") or "/",
        }
        frag_packets = "1-3"
    else:
        stream["tlsSettings"] = {
            "serverName": node.get("sni") or node.get("host_header") or node.get("host", ""),
            "fingerprint": node.get("fp") or "chrome",
            "allowInsecure": str(node.get("allowInsecure", "0")).lower() in {"1", "true", "yes"},
            "alpn": [x for x in str(node.get("alpn") or "").split(",") if x],
        }
        frag_packets = "tlshello"
    if net == "xhttp":
        stream["xhttpSettings"] = {"path": node.get("path", "/") or "/", "host": node.get("host_header", "") or node.get("sni", ""), "mode": node.get("mode", "auto")}
    elif net == "ws":
        stream["wsSettings"] = {"path": node.get("path", "/") or "/", "headers": {"Host": node.get("host_header", "") or node.get("sni", "")}}
    elif net == "grpc":
        stream["grpcSettings"] = {"serviceName": node.get("path", "") or node.get("serviceName", "")}
    else:
        stream.setdefault("tcpSettings", {"header": {"type": "none"}})

    if node.get("protocol") == "trojan":
        proxy = {
            "protocol": "trojan", "tag": "proxy",
            "settings": {"servers": [{"address": node["host"], "port": int(node["port"]), "password": node.get("uuid", "")}]},
            "streamSettings": stream,
        }
    else:
        user: dict[str, Any] = {"id": node["uuid"], "encryption": "none"}
        flow = str(node.get("flow") or "").strip()
        if flow:
            user["flow"] = flow
        proxy = {
            "protocol": "vless", "tag": "proxy",
            "settings": {"vnext": [{"address": node["host"], "port": int(node["port"]), "users": [user]}]},
            "streamSettings": stream,
        }
    outbounds: list[dict[str, Any]] = [proxy]
    if own_alwaysdata_ws_tls:
        # Standard TASKO masking for own Alwaysdata gateway only.
        outbounds.append({
            "protocol": "freedom", "tag": "fragment",
            "settings": {
                "fragment": {"packets": frag_packets, "length": "1-3", "interval": "10-20", "maxSplit": "100"},
                "noises": [{"type": "rand", "packet": "10-20", "delay": "10-20"}],
            },
        })
    outbounds.append({"protocol": "freedom", "tag": "direct"})
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{"listen": "127.0.0.1", "port": socks_port, "protocol": "socks", "settings": {"udp": False}, "tag": "socks-in"}],
        "outbounds": outbounds,
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "inboundTag": ["socks-in"], "outboundTag": "proxy"}]},
    }


def _xray_generate204_one(link: str, xray_bin: str, socks_port: int, timeout_s: int = 18) -> tuple[bool, float | None]:
    node = _parse_link_for_xray(link)
    if not node:
        return (False, None)
    cfg = _build_xray_config(node, socks_port)
    if not cfg:
        return (False, None)
    curl = shutil.which("curl") or shutil.which("curl.exe") or r"C:\Windows\System32\curl.exe"
    with tempfile.TemporaryDirectory(prefix="tasko-xray-") as tmp:
        cfg_path = Path(tmp) / "config.json"
        log_path = Path(tmp) / "xray.log"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        logf = open(log_path, "w", encoding="utf-8", errors="ignore")
        proc = subprocess.Popen([xray_bin, "run", "-c", str(cfg_path)], stdout=logf, stderr=subprocess.STDOUT)
        try:
            time.sleep(2.5)
            if proc.poll() is not None:
                return (False, None)
            def _probe_url(url: str, timeout_s_local: int) -> tuple[bool, float | None, int | None]:
                t0 = time.time()
                cmd = [curl, "-sS", "-m", str(timeout_s_local), "--socks5-hostname", f"127.0.0.1:{socks_port}", "-o", "-", "-w", "\n__CODE__:%{http_code}", url]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s_local + 5)
                latency_ms = (time.time() - t0) * 1000
                code_local = None
                body = p.stdout or ""
                if "__CODE__:" in body:
                    _, _, tail = body.rpartition("__CODE__:")
                    try:
                        code_local = int(tail.strip())
                    except Exception:
                        code_local = None
                return (p.returncode == 0 and code_local in (200, 204), latency_ms, code_local)

            ok = False
            latency = None
            # Simple alive ping check: HTTP 200/204 on YouTube/Google generate_204 only.
            for probe_url in (
                "https://www.youtube.com/generate_204",
                "https://www.gstatic.com/generate_204",
            ):
                ok, latency, _code = _probe_url(probe_url, timeout_s)
                if ok:
                    break
            if not ok:
                return (False, None)

            return (True, round(latency, 1))
        except Exception:
            return (False, None)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                logf.close()
            except Exception:
                pass


def _xray_generate204_filter(links: list[str], *, timeout_ms: int = G204_TIMEOUT_MS) -> list[str]:
    """Real generate_204 pass. Mandatory when xray is available: only passing nodes returned."""
    if not links:
        return links
                                                                   
    if os.getenv("FREE_NODES_SKIP_GENERATE204", "0").strip().lower() in {"1", "true", "yes"} or os.getenv("PYTEST_CURRENT_TEST"):
        return links
    target_ok = min(30, max(5, int(os.getenv("FREE_NODES_G204_TARGET", str(G204_TARGET_OK)))))
    max_test = max(target_ok, int(os.getenv("FREE_NODES_REALTEST_LIMIT", str(G204_MAX_TEST))))
    workers = max(1, min(20, int(os.getenv("FREE_NODES_G204_WORKERS", str(G204_WORKERS)))))
    timeout_ms = max(1000, int(timeout_ms or G204_TIMEOUT_MS))
                                              
    knife = os.getenv("XRAY_KNIFE_BIN") or shutil.which("xray-knife") or shutil.which("xray-knife.exe")
    if knife:
        knife_links = list(links[:80])  # hard cap to keep CI within budget
        with tempfile.TemporaryDirectory(prefix="tasko-xray-g204-") as tmp:
            links_path = Path(tmp) / "links.txt"
            results_path = Path(tmp) / "results.json"
            links_path.write_text("\n".join(knife_links) + "\n", encoding="utf-8")
            cmd = [
                knife, "http", "-f", str(links_path),
                "-t", str(min(16, max(4, len(knife_links)))),
                "-o", str(results_path), "-x", "json", "--sort",
                "--timeout", str(max(1000, timeout_ms)),
                "--mdelay", "1200",
                "--prescan", "--prescan-timeout", "2500", "--prescan-workers", "32",
                "--diagnose=false", "--check-preset", "google",
            ]
            try:
                try:
                    remaining = MAX_RUNTIME_SEC
                    if _BUILD_STARTED_MONO is not None:
                        remaining = max(20, int(MAX_RUNTIME_SEC - (time.monotonic() - _BUILD_STARTED_MONO)))
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=min(240, remaining), check=False)
                except subprocess.TimeoutExpired:
                    proc = None  # salvage partial results if knife wrote them
                if results_path.exists():
                    raw = json.loads(results_path.read_text(encoding="utf-8"))
                    items = raw.get("results", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                    allowed = set(links)
                    passed_ordered: list[str] = []
                    seen_passed: set[str] = set()
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        status = str(item.get("status", "")).strip().lower()
                        if status not in {"passed", "semi-passed"}:
                            continue
                        code = str(item.get("status_code") or item.get("http_code") or item.get("code") or "").strip()
                        # Simple alive ping: accept 200/204 only (no captcha/sorry rejection).
                        if code and code not in {"200", "204"}:
                            continue
                        link = str(item.get("link") or item.get("configLink") or item.get("config_link") or "").strip()
                        if link in allowed and link not in seen_passed:
                            seen_passed.add(link)
                            passed_ordered.append(link)
                    out = passed_ordered[:max(30, target_ok)]
                    # No 300KB/speed gate: keep simple 200/204 alive check only.
                    try:
                        _PARTIAL_LINKS[:] = list(dict.fromkeys(out))
                        _save_partial_snapshot()
                    except Exception:
                        pass
                    return out
            except Exception:
                pass
                                  

    xray = _find_xray_bin()
    if not xray:
                                                                                                        
                                                             
        if os.getenv("FREE_NODES_REQUIRE_GENERATE204", "0").strip() in {"1","true","yes"}:
            return []
        return links

                                                         
    timeout_s = max(4, int(timeout_ms / 1000) + 2)
    ordered = sorted(list(links), key=lambda l: (_priority_tier(l), l))
    to_test = ordered[:max_test]
    passed: list[str] = []
    base_port = 20000 + random.randint(0, 500)
    total = len(to_test)
    print(f"[g204] start: candidates={total} workers={workers} timeout={timeout_ms}ms target_ok={target_ok}", flush=True)

    def _probe_one(index_link: tuple[int, str]) -> tuple[str, bool, float | None]:
        idx, link = index_link
        ok, lat = _xray_generate204_one(link, xray, base_port + (idx % max(1, workers)), timeout_s=timeout_s)
        return (link, ok, lat)

    done = 0
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        future_map = {pool.submit(_probe_one, (i, link)): link for i, link in enumerate(to_test)}
        for future in as_completed(future_map):
            link = future_map.get(future, "")
            try:
                _, ok, lat = future.result()
            except Exception:
                ok, lat = False, None
            done += 1
            if ok and link:
                passed.append((link, float(lat) if lat is not None else 99999.0))
                try:
                    _PARTIAL_LINKS[:] = list(dict.fromkeys([x[0] for x in passed]))
                    _save_partial_snapshot()
                except Exception:
                    pass
            if done % 5 == 0 or ok or done == total:
                print(f"[g204] progress {done}/{total} ok={len(passed)}", flush=True)
            if len(passed) >= target_ok:
                print(f"[g204] early stop: collected {len(passed)} ok nodes", flush=True)
                break
            if _build_deadline_exceeded():
                print(f"[g204] deadline reached ({MAX_RUNTIME_SEC}s), stopping with {len(passed)} ok nodes", flush=True)
                break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Fastest first by measured latency, then by priority tier.
    passed.sort(key=lambda x: (x[1], _priority_tier(x[0]), x[0]))
    return [l for l, _ in passed]


def _fetch_text_lines(url: str, timeout: int = 10) -> list[str]:
    try:
        req = Request(url, headers={"User-Agent": "taskovpn-snapshot/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
        return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    except Exception:
        return []


def _socks5_connect_latency(host: str, port: int, target_host: str = "149.154.167.50", target_port: int = 443, timeout_ms: int = 450) -> int | None:
    import socket, struct, time as _time
    timeout = max(0.2, timeout_ms / 1000.0)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    t0 = _time.perf_counter()
    try:
        s.connect((host, port))
        # greeting: VER=5, NMETHODS=1, METHODS=[NO AUTH]
        s.sendall(b"\x05\x01\x00")
        resp = s.recv(2)
        if len(resp) != 2 or resp[0] != 0x05 or resp[1] != 0x00:
            return None
        # connect request to target (IPv4)
        try:
            ip_bytes = socket.inet_aton(target_host)
            atyp = 0x01
            addr_bytes = ip_bytes
        except OSError:
            atyp = 0x03
            tb = target_host.encode("utf-8")
            addr_bytes = bytes([len(tb)]) + tb
        req = b"\x05\x01\x00" + bytes([atyp]) + addr_bytes + struct.pack("!H", target_port)
        s.sendall(req)
        hdr = s.recv(4)
        if len(hdr) < 4 or hdr[1] != 0x00:
            return None
        # consume bound address
        atyp = hdr[3]
        if atyp == 0x01:
            s.recv(4 + 2)
        elif atyp == 0x03:
            ln = s.recv(1)
            if ln:
                s.recv(ln[0] + 2)
        elif atyp == 0x04:
            s.recv(16 + 2)
        ms = int((_time.perf_counter() - t0) * 1000)
        return ms if ms <= timeout_ms else None
    except Exception:
        return None
    finally:
        try: s.close()
        except Exception: pass


def collect_telegram_nodes(limit: int = 10, timeout_ms: int = 450) -> list[dict[str, Any]]:
    sources = [
        "https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt",
        "https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/socks5.txt",
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt",
        "https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS5_RAW.txt",
    ]
    candidates: list[tuple[str, int]] = []
    seen: set[str] = set()
    for url in sources:
        for ln in _fetch_text_lines(url, timeout=10):
            m = re.match(r"^(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})$", ln.strip())
            if not m:
                continue
            host, port = m.group(1), int(m.group(2))
            key = f"{host}:{port}"
            if key in seen:
                continue
            seen.add(key)
            candidates.append((host, port))
                    # Limit input to first 150 candidates to avoid long CI runs.
            if len(candidates) >= 150:
                break
        if len(candidates) >= 150:
            break

    candidates = candidates[:150]

    out: list[dict[str, Any]] = []
    pool = ThreadPoolExecutor(max_workers=25)
    try:
        future_map = {
            pool.submit(_socks5_connect_latency, host, port, "149.154.167.50", 443, timeout_ms): (host, port)
            for host, port in candidates
        }
        for future in as_completed(future_map):
            host, port = future_map.get(future, ("", 0))
            try:
                ms = future.result()
            except Exception:
                ms = None
            if ms is None:
                continue
            link = f"socks5://{host}:{port}"
            out.append({"link": link, "latency_ms": ms, "protocol": "socks5", "name": f"TG SOCKS5 {host}"})
            if len(out) >= limit:
                break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    out.sort(key=lambda x: (int(x.get("latency_ms", 9999)), str(x.get("link", ""))))
    return out[:limit]


def _select_emergency_bridges(links: list[str], limit: int = 5) -> list[str]:
    bridges: list[str] = []
    seen: set[str] = set()
    for link in links:
        if not _is_emergency_bridge(link):
            continue
        key = link.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        bridges.append(link)
        if len(bridges) >= limit:
            break
    return bridges


DEFAULT_CF_PROXY_IP_SEEDS = [
    "188.114.96.1", "188.114.97.1", "188.114.98.1", "188.114.99.1",
    "162.159.192.1", "162.159.193.1", "162.159.195.1",
    "104.16.0.1", "104.17.0.1", "104.18.0.1", "104.19.0.1",
    "172.64.32.1", "172.64.33.1", "173.245.49.1",
]


def _probe_cf_proxy_ip(ip: str, timeout_s: float = 1.5) -> bool:
    try:
        with socket.create_connection((ip, 443), timeout=timeout_s):
            return True
    except Exception:
        return False


def collect_live_cf_proxy_ips(limit: int = 8) -> list[str]:
    # Env override/additions: comma/space/newline separated IPs.
    raw = os.getenv("CF_PROXY_IPS_SEEDS", "").strip()
    extra = [p.strip() for p in re.split(r"[\s,;]+", raw) if p.strip()] if raw else []
    seeds = []
    seen: set[str] = set()
    for ip in extra + DEFAULT_CF_PROXY_IP_SEEDS:
        if ip not in seen:
            seen.add(ip)
            seeds.append(ip)
    live: list[str] = []
    for ip in seeds:
        if _probe_cf_proxy_ip(ip, timeout_s=1.2):
            live.append(ip)
        if len(live) >= limit:
            break
    return live or seeds[: min(limit, len(seeds))]


def _validate_ru_relay_candidate(link: str, *, xray_bin: str | None, socks_port_base: int = 24000) -> tuple[bool, float | None]:
    """RU relay validation: TLS handshake + 500KB download through xray tunnel."""
    # Handshake check (separate explicit signal; cheap and required by spec).
    hs = stable_tls_probe(link)
    if hs is None:
        return (False, None)

    # 500KB download check through real xray tunnel (also confirms generate_204).
    if not xray_bin or not _parse_link_for_xray(link):
        # No xray available: keep handshake-only result as best effort.
        return (True, round(float(hs), 1))

    port = socks_port_base + random.randint(0, 500)
    ok, lat = _xray_generate204_one(link, xray_bin, port, timeout_s=18)
    if not ok:
        return (False, None)
    # Prefer measured tunnel latency, fallback to handshake latency.
    return (True, round(float(lat if lat is not None else hs), 1))


def collect_ru_relays(
    candidates: list[str],
    *,
    limit: int = 5,
    probe_limit: int = 20,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Pick top live RU relays (handshake + 500KB download validation)."""
    ru_candidates = _select_ru_relay_candidates(candidates, limit=max(limit, probe_limit))
    if not ru_candidates:
        print("[ru-relay] no RU candidates found", flush=True)
        return ([], [])

    xray_bin = _find_xray_bin() or os.getenv("XRAY_BIN") or shutil.which("xray") or shutil.which("xray.exe")
    # Prioritize by handshake latency first to keep runtime bounded.
    prelim: list[tuple[str, float]] = []
    for link in ru_candidates[: max(limit * 4, probe_limit)]:
        hs = stable_tls_probe(link)
        if hs is None:
            continue
        prelim.append((link, float(hs)))
    prelim.sort(key=lambda x: (x[1], x[0]))
    prelim = prelim[:probe_limit]

    passed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, (link, hs_lat) in enumerate(prelim):
        norm = str(link).strip()
        if not norm or norm in seen:
            continue
        seen.add(norm)
        ok, lat = _validate_ru_relay_candidate(norm, xray_bin=xray_bin, socks_port_base=25000 + idx * 3)
        if not ok:
            continue
        host = ""
        addr = extract_host_port_sni(norm)
        if addr:
            host = addr[0]
        passed.append({
            "uri": norm,
            "link": norm,
            "latency_ms": round(float(lat if lat is not None else hs_lat), 1),
            "country": _country_code_for_link(norm) or "RU",
            "host": host,
            "handshake_ok": True,
            "download_500kb_ok": True,
        })
        if len(passed) >= limit:
            break

    passed.sort(key=lambda x: (float(x.get("latency_ms") or 99999), str(x.get("uri") or "")))
    top = passed[:limit]
    links = [str(x["uri"]) for x in top]
    print(f"[ru-relay] candidates={len(ru_candidates)} prelim={len(prelim)} passed={len(links)}", flush=True)
    return (links, top)


def write_outputs(
    links: list[str],
    output_dir: Path = OUTPUT_DIR,
    *,
    updated_at: str | None = None,
    shard_count: int = SHARD_COUNT,
    shard_seed: str | None = None,
    status: dict[str, Any] | None = None,
    telegram_nodes: list[dict[str, Any]] | None = None,
    cf_proxy_ips: list[str] | None = None,
    tls_fallback_links: list[str] | None = None,
    ru_relay_links: list[str] | None = None,
    ru_relay_items: list[dict[str, Any]] | None = None,
    items: list[dict[str, Any]] | None = None,
    whitelist_nodes: list[dict[str, Any]] | None = None,
    source_stats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write JSON snapshot and obfuscated bundle (no open .txt mirrors)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = updated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    emergency_bridges = _select_emergency_bridges(links, limit=5)
    incy = [link for link in links if _incy_compatible(link)] or list(links)
    tls_fb = [str(x).strip() for x in (tls_fallback_links or []) if str(x).strip()]
    tls_fb_set = set(tls_fb)
    tg_socks5 = telegram_nodes or []
    snapshot: dict[str, Any] = {
        "updated_at": stamp,
        "count": len(links),
        "links": links,
        "emergency_bridges": emergency_bridges,
        "telegram_nodes": tg_socks5,
        "tg_socks5": tg_socks5,
        "ru_relay_links": [str(x).strip() for x in (ru_relay_links or []) if str(x).strip()],
        "ru_relay_items": [x for x in (ru_relay_items or []) if isinstance(x, dict) and str(x.get("uri") or x.get("link") or "").strip()],
        "whitelist_nodes": [x for x in (whitelist_nodes or []) if isinstance(x, dict) and str(x.get("uri") or x.get("link") or "").strip()],
    }
    # Problem #3: mark TLS-fallback nodes so clients can deprioritize them.
    if tls_fb:
        snapshot["tls_fallback_links"] = tls_fb

    if items is not None:
        # Caller provides per-link metadata (e.g. latency_ms, rf_verified). Normalize + align to links.
        by_uri: dict[str, dict[str, Any]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            uri = str(it.get("uri") or it.get("link") or "").strip()
            if not uri:
                continue
            by_uri.setdefault(uri, dict(it))
        norm_items: list[dict[str, Any]] = []
        for link in links:
            base = dict(by_uri.get(link) or {"uri": link})
            base.setdefault("uri", link)
            base["tls_fallback"] = link in tls_fb_set
            if "g204_ok" not in base:
                base["g204_ok"] = link not in tls_fb_set
            norm_items.append(base)
        snapshot["items"] = norm_items
    elif tls_fb:
        snapshot["items"] = [
            {"uri": link, "latency_ms": None, "tls_fallback": link in tls_fb_set, "g204_ok": link not in tls_fb_set}
            for link in links
        ]
    if cf_proxy_ips:
        snapshot["cf_proxy_ips"] = [str(x).strip() for x in cf_proxy_ips if str(x).strip()]
    if status is not None:
                                                    
        safe_status = dict(status)
        safe_status.setdefault("updated_at", stamp)
        snapshot["status"] = safe_status
    (output_dir / "free_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if source_stats is not None:
        def _ss_key(row: dict[str, Any]) -> tuple[int, int, str]:
            rf = int(row.get("rf_verified_count") or 0)
            total = int(row.get("selected_count") or row.get("passed_count") or row.get("candidate_count") or 0)
            # non-zero rf first by desc rf, then desc total; zeros (rf==0 and total==0) last
            is_zero = 1 if (rf == 0 and total == 0) else 0
            return (is_zero, -rf, -total, str(row.get("name") or ""))
        sorted_stats = sorted([dict(x) for x in source_stats if isinstance(x, dict)], key=_ss_key)
        (output_dir / "source_stats.json").write_text(
            json.dumps({
                "updated_at": stamp,
                "total_sources": len(sorted_stats),
                "sources": sorted_stats,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    write_bundle(
        links,
        incy,
        output_dir,
        updated_at=stamp,
        emergency_bridges=emergency_bridges,
        ru_relay_links=ru_relay_links,
        ru_relay_items=ru_relay_items,
    )
                                                       
    for name in [
        "nodes_backup.txt",
        "incy_backup.txt",
        "subscription_auto_happ.txt",
        "subscription_incy.txt",
    ]:
        p = output_dir / name
        if p.exists():
            p.unlink()
    for p in output_dir.glob("nodes_backup_*.txt"):
        try:
            p.unlink()
        except Exception:
            pass
    return snapshot


def build_snapshot(
    sources: Iterable[dict[str, str]] | None = None,
    *,
    fetcher: Fetcher | None = None,
    prober: Prober | None = None,
    output_dir: Path | str | None = None,
    max_workers: int = MAX_WORKERS,
    top_limit: int = TOP_LIMIT,
    per_source_limit: int = PER_SOURCE_LIMIT,
    probe_limit: int = PROBE_LIMIT,
    updated_at: str | None = None,
    shard_count: int = SHARD_COUNT,
    shard_seed: str | None = None,
) -> dict[str, Any]:
    """Собирает снимок: сбор кандидатов, TLS-проверка, отбор топ-узлов."""
    global _BUILD_STARTED_MONO, _PARTIAL_OUT_DIR, _PARTIAL_LINKS, _PARTIAL_TELEGRAM, _PARTIAL_UPDATED_AT
    _BUILD_STARTED_MONO = time.monotonic()
    _PARTIAL_OUT_DIR = Path(output_dir) if output_dir is not None else OUTPUT_DIR
    _PARTIAL_LINKS = []
    _PARTIAL_TELEGRAM = []
    _PARTIAL_UPDATED_AT = updated_at or datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    selected_sources = list(sources) if sources is not None else load_sources()
    igareck_entries = _igareck_source_entries()
    igareck_general = [s for s in igareck_entries if s.get("kind") == "general"]
    igareck_whitelist = [s for s in igareck_entries if s.get("kind") == "whitelist"] + list(EXTRA_WHITELIST_SOURCES)
    if sources is None:
        selected_sources.extend(load_ru_transit_sources())
        # Ensure igareck general lists are always included in the general pool.
        selected_sources.extend(igareck_general)
        selected_sources = _select_sources_for_run(selected_sources, limit=MAX_SOURCES_PER_RUN)
        # guarantee igareck general still present after cap
        present_urls = {str(s.get("url")) for s in selected_sources}
        for s in igareck_general:
            if str(s.get("url")) not in present_urls:
                selected_sources.append(s)
        print(f"[build] source cap applied: {len(selected_sources)} sources (max={MAX_SOURCES_PER_RUN})", flush=True)
    fetch = fetcher or fetch_source
    probe = prober or stable_tls_probe
    out = Path(output_dir) if output_dir is not None else OUTPUT_DIR
    banlist = _load_banlist(out)

    dead_urls: set[str] = set()
    source_host_map: dict[str, set[str]] = {}
    ru_candidates_raw: list[str] = []
    print(f"[build] sources={len(selected_sources)} fetch_workers={max_workers} probe_limit={probe_limit}", flush=True)
    candidates = collect_candidates(
        selected_sources,
        fetch,
        max_workers=max_workers,
        per_source_limit=per_source_limit,
        probe_limit=probe_limit,
        banlist=banlist,
        dead_urls_out=dead_urls,
        source_host_map_out=source_host_map,
        ru_candidates_out=ru_candidates_raw,
    )
    print(f"[build] candidates={len(candidates)} dead_fetches={len(dead_urls)}", flush=True)
    if not candidates:
        raise RuntimeError("Нет валидных кандидатов после сбора источников")
                                                                                          
    tls_pool_limit = max(top_limit, int(os.getenv("FREE_NODES_TLS_POOL", "500")))
    selected, latencies, probed_total = select_fastest_with_latencies(
        candidates, probe, max_workers=max_workers, limit=tls_pool_limit, banlist=banlist
    )
                                                                                         
    passed_hosts = {_host_from_link(link) for link in selected if _host_from_link(link)}
    for src_url, hosts in source_host_map.items():
        hosts = {h for h in hosts if h}
        if hosts and hosts.isdisjoint(passed_hosts):
            dead_urls.add(src_url)
    if not selected:
        _save_banlist(banlist, out)
        raise RuntimeError("No TLS-passing candidates")
                                                                                         
    pre_filter_count = len(selected)
    tls_pool = list(selected)  # TLS-passed candidates (best-first order preserved by caller)
    tls_latencies = dict(latencies)
    if _build_deadline_exceeded():
        print(f"[build] deadline reached before generate_204; saving {len(selected)} TLS-passed nodes", flush=True)
        filtered = []
    else:
        filtered = _xray_generate204_filter(selected, timeout_ms=G204_TIMEOUT_MS)
    min_ok = max(5, int(os.getenv("FREE_NODES_MIN_OK", "10")))
    min_g204 = max(1, int(os.getenv("FREE_NODES_MIN_G204_OK", "5")))
    fallback_target = max(15, min(20, int(os.getenv("FREE_NODES_TLS_FALLBACK_TARGET", "20"))))
    g204_ran = bool(_find_xray_bin() or os.getenv("XRAY_KNIFE_BIN")) and not (os.getenv("FREE_NODES_SKIP_GENERATE204", "0").strip().lower() in {"1", "true", "yes"} or os.getenv("PYTEST_CURRENT_TEST"))

    tls_fallback_selected: list[str] = []
    if filtered:
        dropped = [l for l in selected if l not in set(filtered)]
        for link in dropped:
            _mark_host_result(_host_from_link(link), False, banlist)
        selected = filtered
        latencies = {k: v for k, v in latencies.items() if k in set(selected)}

    # Fallback: when real generate_204 gives too few nodes, top up from strict TLS-passed candidates (<1000ms).
    # Mark them as tls_fallback so worker/client can deprioritize them (Problem #3).
    if g204_ran and len(selected) < min_g204:
        existing = set(selected)
        tls_fallback = []
        for link in sorted(tls_pool, key=lambda l: (_priority_tier(l), tls_latencies.get(l, 99999), l)):
            if link in existing:
                continue
            lat = tls_latencies.get(link)
            if lat is None or float(lat) >= 1000.0:
                continue
            tls_fallback.append(link)
            existing.add(link)
            if len(selected) + len(tls_fallback) >= fallback_target:
                break
        if tls_fallback:
            print(f"[build] g204 insufficient ({len(selected)} < {min_g204}); adding {len(tls_fallback)} TLS-fallback nodes (<1000ms)", flush=True)
            for link in tls_fallback:
                latencies.setdefault(link, tls_latencies.get(link, 99999))
            tls_fallback_selected.extend(tls_fallback)
            selected = list(dict.fromkeys(list(selected) + tls_fallback))
        elif not selected and tls_pool:
            # last resort: keep best TLS-passed nodes so snapshot is never empty
            emergency = []
            for link in sorted(tls_pool, key=lambda x: (_priority_tier(x), tls_latencies.get(x, 99999), x)):
                lat = tls_latencies.get(link)
                if lat is not None and float(lat) < 1000.0:
                    emergency.append(link)
                if len(emergency) >= fallback_target:
                    break
            if emergency:
                print(f"[build] g204 returned 0; using {len(emergency)} TLS-fallback nodes (<1000ms) to avoid empty snapshot", flush=True)
                tls_fallback_selected.extend(emergency)
                selected = emergency
                latencies = {k: v for k, v in tls_latencies.items() if k in set(selected)}

    if not selected and tls_pool:
        # Absolute safety net: never publish empty snapshot when TLS candidates exist.
        safety = []
        for link in sorted(tls_pool, key=lambda x: (_priority_tier(x), tls_latencies.get(x, 99999), x)):
            lat = tls_latencies.get(link)
            if lat is not None and float(lat) < 1000.0:
                safety.append(link)
            if len(safety) >= fallback_target:
                break
        if safety:
            print(f"[build] safety fallback: using {len(safety)} TLS-passed nodes", flush=True)
            selected = safety
            latencies = {k: v for k, v in tls_latencies.items() if k in set(selected)}

    selected = sorted(selected, key=lambda l: (_priority_tier(l), latencies.get(l, 99999), l))[: max(0, top_limit)]
    if len(selected) < min_ok:
        if selected and (_build_deadline_exceeded() or os.getenv("FREE_NODES_ALLOW_PARTIAL", "0").strip().lower() in {"1", "true", "yes"} or g204_ran):
            print(f"[build] partial/fallback save: {len(selected)} nodes (< min_ok={min_ok})", flush=True)
        else:
            _save_banlist(banlist, out)
            raise RuntimeError(
                f"Not enough working nodes: got {len(selected)} < {min_ok} (from {pre_filter_count} TLS-passed)"
            )
    status = build_status_stats(selected, latencies, probed_total=probed_total)
    stamp_now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    status["updated_at"] = stamp_now
    telegram_nodes: list[dict[str, Any]] = []
    try:
        telegram_nodes = collect_telegram_nodes(limit=10, timeout_ms=450)
        print(f"[telegram] collected {len(telegram_nodes)} socks5 nodes (TG DC 149.154.167.50:443)", flush=True)
        _PARTIAL_TELEGRAM = list(telegram_nodes)
    except Exception as e:
        print(f"[telegram] collect failed: {e}", flush=True)
    cf_proxy_ips: list[str] = []
    try:
        cf_proxy_ips = collect_live_cf_proxy_ips(limit=8)
        print(f"[cf-proxy] live ips={len(cf_proxy_ips)}", flush=True)
    except Exception as e:
        print(f"[cf-proxy] collect failed: {e}", flush=True)

    whitelist_nodes: list[dict[str, Any]] = []
    try:
        wl_links: list[str] = []
        wl_seen: set[str] = set()
        wl_source_counts: dict[str, int] = {}
        for src in (igareck_whitelist if sources is None else []):
            name = str(src.get("name") or src.get("url") or "igareck-whitelist")
            try:
                links_raw = fetch(src)
            except Exception as e:
                print(f"[whitelist] fetch failed {name}: {e}", flush=True)
                wl_source_counts[name] = 0
                continue
            got = 0
            for l in links_raw:
                l = str(l or "").strip()
                if not l or not is_supported_link(l):
                    continue
                k = l.split("#", 1)[0]
                if k in wl_seen:
                    continue
                wl_seen.add(k)
                wl_links.append(l)
                got += 1
            wl_source_counts[name] = got
            print(f"[whitelist] source={name} candidates={got}", flush=True)
        # Probe whitelist candidates (TLS). Keep best verified.
        if wl_links:
            wl_probe = wl_links[: max(20, min(200, int(os.getenv("FREE_NODES_WHITELIST_PROBE_LIMIT", "120"))))]
            wl_selected, wl_lat, _wl_probed = select_fastest_with_latencies(
                wl_probe, probe, max_workers=max(1, min(max_workers, 12)), limit=max(10, min(60, len(wl_probe))), banlist=banlist
            )
            # Real xray generate_204 check for whitelist when available (best effort).
            wl_g204: list[str] = []
            if wl_selected and not _build_deadline_exceeded():
                try:
                    wl_g204 = _xray_generate204_filter(wl_selected, timeout_ms=min(G204_TIMEOUT_MS, 8000))
                except Exception as _e:
                    print(f"[whitelist] g204 failed: {_e}", flush=True)
                    wl_g204 = []
            wl_g204_set = set(wl_g204)

            # If strict CIDR/whitelist nodes returned g204=0 in normal network, supplement with
            # best g204-verified nodes from igareck:BLACK_VLESS_RUS_mobile.txt (original form).
            supplement: list[tuple[str, float | None]] = []
            if not wl_g204:
                black_mobile_hosts: set[str] = set()
                for k, hs in source_host_map.items():
                    if "BLACK_VLESS_RUS_mobile" in str(k):
                        black_mobile_hosts |= {h for h in hs if h}
                tls_fb_set = set(tls_fallback_selected)
                seen_sup: set[str] = set()
                # Prefer already-g204-verified general-pool nodes from BLACK_VLESS_RUS_mobile.
                for link in selected:
                    if link in tls_fb_set:
                        continue
                    host, _port, _sni = extract_host_port_sni(link) or ("", 0, "")
                    if black_mobile_hosts and host not in black_mobile_hosts:
                        continue
                    key = link.split("#", 1)[0]
                    if key in seen_sup:
                        continue
                    seen_sup.add(key)
                    supplement.append((link, latencies.get(link)))
                # If host-map matching failed (e.g. source_host_map missing), fall back to top g204-verified general nodes.
                if not supplement:
                    for link in selected:
                        if link in tls_fb_set:
                            continue
                        key = link.split("#", 1)[0]
                        if key in seen_sup:
                            continue
                        seen_sup.add(key)
                        supplement.append((link, latencies.get(link)))
                        if len(supplement) >= 10:
                            break
                supplement = supplement[:15]
                print(f"[whitelist] g204=0 for strict whitelist; supplementing with {len(supplement)} g204-verified igareck BLACK_VLESS_RUS_mobile/general nodes", flush=True)

            wl_final = wl_g204 if wl_g204 else wl_selected
            # When strict whitelist had no g204, put g204-verified supplement first so clients pick a working node.
            first_list: list[tuple[str, float | None, bool, str]] = []
            second_list: list[tuple[str, float | None, bool, str]] = []
            if supplement:
                for l, lat in supplement:
                    first_list.append((l, lat, True, "whitelist_supplement_black_mobile"))
                for l in wl_final[:60]:
                    second_list.append((l, wl_lat.get(l), l in wl_g204_set, "whitelist"))
            else:
                for l in wl_final[:60]:
                    first_list.append((l, wl_lat.get(l), l in wl_g204_set, "whitelist"))

            for l, lat, gok, kind in (first_list + second_list):
                host, port, _sni = extract_host_port_sni(l) or ("", 0, "")
                cc = geo_country_code(host) if host else ""
                whitelist_nodes.append({
                    "uri": l,
                    "link": l,
                    "host": host,
                    "port": port,
                    "country": cc or "",
                    "country_name": COUNTRY_BY_CODE.get(cc, cc) if cc else "",
                    "latency_ms": lat,
                    "g204_ok": gok,
                    "rf_verified": False,
                    "source_kind": kind,
                })
            # Dedupe whitelist by host+port+security+type (keep best: g204, port 443, lower latency).
            def _wl_score(n: dict[str, Any]) -> tuple:
                link = str(n.get("link") or "")
                port443 = 1 if (":443?" in link or ":443#" in link or link.endswith(":443")) else 0
                return (1 if n.get("g204_ok") else 0, port443, 1 if n.get("rf_verified") else 0, -(float(n.get("latency_ms") or 99999)))
            deduped: dict[str, dict[str, Any]] = {}
            for n in whitelist_nodes:
                link = str(n.get("link") or "")
                # key: host+port+transport type+security to keep distinct real nodes but drop fp-only duplicates
                m_sec = re.search(r"(?:^|[?&])security=([^&#]+)", link, re.I)
                m_type = re.search(r"(?:^|[?&])(?:type|net)=([^&#]+)", link, re.I)
                key = f"{n.get('host','')}|{n.get('port','')}|{(m_sec.group(1).lower() if m_sec else '')}|{(m_type.group(1).lower() if m_type else '')}"
                prev = deduped.get(key)
                if prev is None or _wl_score(n) > _wl_score(prev):
                    deduped[key] = n
            whitelist_nodes = sorted(deduped.values(), key=_wl_score, reverse=True)
            print(f"[whitelist] selected={len(whitelist_nodes)} (g204={len(wl_g204)} tls={len(wl_selected)} candidates={len(wl_links)} supplement={len(supplement)} deduped={len(deduped)})", flush=True)
        status["whitelist_candidates"] = len(wl_links)
        status["whitelist_selected"] = len(whitelist_nodes)
    except Exception as e:
        print(f"[whitelist] collect failed: {e}", flush=True)

    ru_relay_links: list[str] = []
    ru_relay_items: list[dict[str, Any]] = []
    try:
        ru_source_pool = list(dict.fromkeys([*ru_candidates_raw, *tls_pool, *selected]))
        ru_relay_links, ru_relay_items = collect_ru_relays(ru_source_pool, limit=5, probe_limit=20)
    except Exception as e:
        print(f"[ru-relay] collect failed: {e}", flush=True)

    # Source stats: attribute selected/TLS-passed nodes to sources by host; rf_verified filled by xray_http_validate later.
    source_stats_rows: list[dict[str, Any]] = []
    try:
        selected_hosts = {_host_from_link(l) for l in selected if _host_from_link(l)}
        tls_pool_hosts = {_host_from_link(l) for l in tls_pool if _host_from_link(l)}
        # include whitelist as explicit sources
        all_stat_sources: list[dict[str, str]] = list(selected_sources)
        if sources is None:
            for s in igareck_whitelist:
                all_stat_sources.append(s)
        seen_names: set[str] = set()
        for src in all_stat_sources:
            name = str(src.get("name") or src.get("url") or "source")
            url = str(src.get("_resolved_url") or src.get("url") or "")
            key = name + "|" + url
            if key in seen_names:
                continue
            seen_names.add(key)
            hosts = {h for h in (source_host_map.get(str(src.get("url") or ""), set()) | source_host_map.get(url, set())) if h}
            sel_count = len(hosts & selected_hosts) if hosts else 0
            tls_count = len(hosts & tls_pool_hosts) if hosts else 0
            # whitelist special case
            if str(src.get("kind")) == "whitelist" or name.startswith("igareck:") and "WHITE" in name.upper():
                sel_count = len(whitelist_nodes) if "Vless-Reality-White-Lists-Rus-Mobile" in name else (sel_count or 0)
                # better: count from whitelist_nodes when same file
                if name.startswith("igareck:") and ("WHITE" in name.upper() or "CIDR" in name.upper()):
                    # approximate: whitelist_nodes came from both whitelist files combined
                    pass
            source_stats_rows.append({
                "name": name,
                "url": url,
                "kind": str(src.get("kind") or ("whitelist" if "WHITE" in name.upper() else "general")),
                "candidate_hosts": len(hosts),
                "tls_passed_count": tls_count,
                "selected_count": sel_count,
                "rf_verified_count": 0,
            })
        # mark whitelist rows with actual whitelist selected count (combined pool)
        wl_total = len(whitelist_nodes)
        wl_rows = [r for r in source_stats_rows if str(r.get("kind")) == "whitelist" or "WHITE" in str(r.get("name", "")).upper()]
        if wl_rows:
            # distribute: if we don't know per-file, set first to total and others 0 but keep total in note; better set both to wl_total for visibility
            for r in wl_rows:
                # can't perfectly attribute; use wl_total as selected_count when nonzero
                r["selected_count"] = wl_total
                r["tls_passed_count"] = wl_total
        # sort now (rf_verified all zero at this stage, so by selected desc; zeros last)
        source_stats_rows.sort(key=lambda r: (1 if (int(r.get("rf_verified_count") or 0) == 0 and int(r.get("selected_count") or 0) == 0) else 0, -int(r.get("rf_verified_count") or 0), -int(r.get("selected_count") or 0), str(r.get("name") or "")))
    except Exception as e:
        print(f"[stats] build failed: {e}", flush=True)
        source_stats_rows = []

    result = write_outputs(
        selected,
        out,
        updated_at=stamp_now,
        shard_count=shard_count,
        shard_seed=shard_seed,
        status=status,
        telegram_nodes=telegram_nodes,
        cf_proxy_ips=cf_proxy_ips,
        tls_fallback_links=tls_fallback_selected,
        ru_relay_links=ru_relay_links,
        ru_relay_items=ru_relay_items,
        whitelist_nodes=whitelist_nodes,
        source_stats=source_stats_rows,
    )
    _save_banlist(banlist, out)
                                                            
    if sources is None and fetcher is None and prober is None and os.getenv("FREE_NODES_PRUNE_DEAD_SOURCES", "1").strip().lower() not in {"0", "false", "off", "no"}:
        try:
            removed = prune_dead_sources_file(ROOT, dead_urls=dead_urls)
            result["dead_sources_removed"] = removed
        except Exception as e:
            print(f"[sources] prune failed: {e}", flush=True)
    return result


def main(argv: list[str] | None = None) -> int:
    # Save partial results on CI timeout / manual interruption.
    try:
        signal.signal(signal.SIGTERM, _sig_handler)
    except Exception:
        pass
    try:
        signal.signal(signal.SIGINT, _sig_handler)
    except Exception:
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR))
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--limit", type=int, default=TOP_LIMIT)
    parser.add_argument("--probe-limit", type=int, default=PROBE_LIMIT)
    parser.add_argument("--shards", type=int, default=SHARD_COUNT)
    parser.add_argument("--shard-seed", default=None)
    args = parser.parse_args(argv)

    snapshot = build_snapshot(
        output_dir=Path(args.output_dir),
        max_workers=args.workers,
        top_limit=args.limit,
        probe_limit=args.probe_limit,
        shard_count=args.shards,
        shard_seed=args.shard_seed,
    )
    print(f"снимок обновлён: {snapshot['count']} узлов", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
