#!/usr/bin/env python3
"""Harvest fresh VLESS Reality nodes (security=reality, port 443/8443).

Collects from public sources, dedupes, probes TCP+TLS handshake latency in parallel,
and writes top-N fastest live nodes to generated/fast_reality_pool.json.

No secrets. Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "generated" / "fast_reality_pool.json"
TOP_N = int(os.getenv("HARVEST_TOP_N", "20"))
PROBE_TIMEOUT = float(os.getenv("HARVEST_PROBE_TIMEOUT", "3.0"))
MAX_PER_SOURCE = int(os.getenv("HARVEST_MAX_PER_SOURCE", "200"))
MAX_WORKERS = int(os.getenv("HARVEST_MAX_WORKERS", "40"))

SOURCES = [
    # igareck (primary, RF-focused)
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/Vless-Reality-White-Lists-Rus-Mobile.txt",
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/WHITE-CIDR-RU-checked.txt",
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/BLACK_VLESS_RUS_mobile.txt",
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/BLACK_VLESS_RUS.txt",
    # new open RF whitelist/Reality sources (audited 2026-12-24): zieng2/wl, NullCoreDeveloper/cyberportal-mirror
    "https://raw.githubusercontent.com/zieng2/wl/main/vless_lite.txt",
    "https://raw.githubusercontent.com/zieng2/wl/main/vless_universal.txt",
    "https://raw.githubusercontent.com/NullCoreDeveloper/cyberportal-mirror/master/cp-042.txt",
    # other public Reality/VLESS lists
    "https://raw.githubusercontent.com/kort0881/vpn-vless-configs-russia/main/output/vless.txt",
    "https://raw.githubusercontent.com/aviamastersgh/vpn-free-russia/main/verified_configs.txt",
    "https://raw.githubusercontent.com/aviamastersgh/vpn-free-russia/main/ru_configs.txt",
    "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/Splitted-By-Protocol/vless.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Configs/main/Splitted-By-Protocol/vless.txt",
    "https://raw.githubusercontent.com/MatinGhanbari/v2ray-configs/main/subscriptions/filtered/subs/vless.txt",
]

VLESS_RE = re.compile(r"vless://[^\s\"'<>]+", re.IGNORECASE)
ALLOWED_PORTS = {"443", "8443"}


def fetch_text(url: str, timeout: float = 15.0) -> str:
    req = Request(url, headers={"User-Agent": "tasko-harvest/1.0", "Accept": "text/plain,*/*"})
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    return data.decode("utf-8", errors="ignore")


def is_fast_reality(link: str) -> bool:
    try:
        u = urlsplit(link.strip())
        if u.scheme.lower() != "vless":
            return False
        host = (u.hostname or "").strip()
        port = str(u.port or "443")
        if not host or port not in ALLOWED_PORTS:
            return False
        q = parse_qs(u.query)
        security = (q.get("security", [""])[0] or "").lower().strip()
        if security != "reality":
            return False
        pbk = (q.get("pbk", q.get("publicKey", [""]))[0] or "").strip()
        if not pbk:
            return False
        # skip obvious placeholders
        uuid = (u.username or "").lower()
        if uuid in {"", "00000000-0000-0000-0000-000000000000"}:
            return False
        if host in {"0.0.0.0", "127.0.0.1", "localhost"}:
            return False
        return True
    except Exception:
        return False


def normalize_key(link: str) -> str:
    return link.split("#", 1)[0].strip()


def endpoint_key(link: str) -> str:
    """Real endpoint dedupe key: host:port (fallback to full link without remark)."""
    try:
        u = urlsplit(link.strip())
        host = (u.hostname or "").strip().lower()
        port = str(u.port or 443)
        if host:
            return f"{host}:{port}"
    except Exception:
        pass
    return normalize_key(link).lower()


def extract_sni(link: str) -> str:
    try:
        u = urlsplit(link)
        q = parse_qs(u.query)
        sni = (q.get("sni", q.get("host", q.get("servername", [""])))[0] or "").strip()
        return sni or (u.hostname or "")
    except Exception:
        return ""


def probe_link(link: str) -> dict | None:
    try:
        u = urlsplit(link)
        host = (u.hostname or "").strip()
        port = int(u.port or 443)
        sni = extract_sni(link) or host
        if not host:
            return None
        t0 = time.perf_counter()
        # TCP connect
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT) as sock:
            tcp_ms = (time.perf_counter() - t0) * 1000.0
            # TLS handshake (best-effort; Reality may still accept/close differently)
            tls_ms = None
            try:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with ctx.wrap_socket(sock, server_hostname=sni) as ssock:
                    # handshake completed
                    tls_ms = (time.perf_counter() - t0) * 1000.0
                    _ = ssock.version()
            except Exception:
                # TCP reachable but TLS handshake weird; keep TCP latency with penalty
                tls_ms = None
        # Prefer full TLS handshake timing when available; else TCP + small penalty
        latency = tls_ms if tls_ms is not None else (tcp_ms + 150.0)
        if latency <= 0 or latency > (PROBE_TIMEOUT * 1000.0 + 200):
            return None
        return {
            "link": link.strip(),
            "host": host,
            "port": port,
            "sni": sni,
            "tcp_ms": round(tcp_ms, 1),
            "tls_ms": round(tls_ms, 1) if tls_ms is not None else None,
            "latency_ms": round(latency, 1),
        }
    except Exception:
        return None


def main() -> int:
    seen: set[str] = set()
    candidates: list[str] = []
    source_stats: list[dict] = []

    for url in SOURCES:
        stat = {"url": url, "ok": False, "count": 0}
        try:
            text = fetch_text(url)
            found = 0
            for m in VLESS_RE.finditer(text):
                link = m.group(0).strip().rstrip("),.;]")
                if not is_fast_reality(link):
                    continue
                k = endpoint_key(link)
                if not k or k in seen:
                    continue
                seen.add(k)
                candidates.append(link)
                found += 1
                if found >= MAX_PER_SOURCE:
                    break
            stat["ok"] = True
            stat["count"] = found
        except Exception as e:
            stat["error"] = str(e)[:120]
        source_stats.append(stat)

    # Cap total candidates to keep probing cheap
    candidates = candidates[:500]
    print(f"[harvest] candidates={len(candidates)} sources_ok={sum(1 for s in source_stats if s['ok'])}/{len(source_stats)}")

    results: list[dict] = []
    if candidates:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futs = {ex.submit(probe_link, link): link for link in candidates}
            for fut in as_completed(futs):
                try:
                    r = fut.result()
                except Exception:
                    r = None
                if r:
                    results.append(r)

    # Drop slow servers: handshake/latency > 450 ms, then sort strictly by min ping.
    filtered: list[dict] = []
    for x in results:
        hs = x.get("tls_ms")
        latency = float(x.get("latency_ms", 99999))
        handshake = float(hs) if hs is not None else latency
        if handshake > 450:
            continue
        x["handshake_ms"] = round(handshake, 1)
        filtered.append(x)
    results = filtered
    results.sort(key=lambda x: (float(x.get("latency_ms", 99999)), float(x.get("handshake_ms", 99999))))
    top = results[:TOP_N]

    out = {
        "ok": len(top) > 0,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": "harvest_fast_reality.py",
        "criteria": {
            "security": "reality",
            "ports": [443, 8443],
            "probe": "tcp_connect + tls_handshake(best_effort)",
            "probe_timeout_sec": PROBE_TIMEOUT,
            "top_n": TOP_N,
            "dedupe": "host:port",
        },
        "stats": {
            "sources_total": len(SOURCES),
            "sources_ok": sum(1 for s in source_stats if s["ok"]),
            "candidates": len(candidates),
            "live": len(results),
            "selected": len(top),
        },
        "sources": source_stats,
        "links": [x["link"] for x in top],
        "nodes": top,
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[harvest] live={len(results)} selected={len(top)} -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
