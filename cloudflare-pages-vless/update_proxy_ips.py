#!/usr/bin/env python3
"""Fetch and validate public Cloudflare proxy IP candidates for Pages VLESS worker.

No secrets. Sources can be overridden with PROXY_IP_SOURCES (comma/newline URLs).
Outputs a deduplicated list to stdout or --output file.
"""
from __future__ import annotations

import argparse
import os
import re
import socket
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

DEFAULT_SOURCES = [
    # Public community-maintained CF proxy IP lists (no secrets).
    "https://raw.githubusercontent.com/ircfspace/cf-ip-ranges/main/export/cf-ipv4.txt",
    "https://www.cloudflare.com/ips-v4",
]
UA = "taskovpn-proxy-ip-updater/1.0"
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def fetch_text(url: str, timeout: float = 15.0) -> str:
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=timeout) as r:
        return r.read(256 * 1024).decode("utf-8", "ignore")


def collect_ips(sources: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for src in sources:
        try:
            text = fetch_text(src)
        except Exception:
            continue
        for ip in IP_RE.findall(text):
            parts = ip.split(".")
            if len(parts) != 4:
                continue
            try:
                nums = [int(p) for p in parts]
            except ValueError:
                continue
            if any(n < 0 or n > 255 for n in nums):
                continue
            if ip not in seen:
                seen.add(ip)
                out.append(ip)
    return out


def probe_ip(ip: str, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as s:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with ctx.wrap_socket(s, server_hostname="www.cloudflare.com") as tls:
                tls.do_handshake()
                return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--no-probe", action="store_true")
    args = ap.parse_args()

    raw_sources = os.getenv("PROXY_IP_SOURCES", "").strip()
    sources = [s.strip() for s in re.split(r"[\n,]+", raw_sources) if s.strip()] if raw_sources else DEFAULT_SOURCES
    ips = collect_ips(sources)
    if not args.no_probe:
        live: list[str] = []
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {pool.submit(probe_ip, ip): ip for ip in ips[:200]}
            for fut in as_completed(futs):
                if fut.result():
                    live.append(futs[fut])
        ips = live
    ips = ips[: max(1, args.limit)]
    text = "\n".join(ips) + ("\n" if ips else "")
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
