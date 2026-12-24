# -*- coding: utf-8 -*-
"""Refresh cloudflare/src/seed_nodes.ts from generated snapshots and public whitelist sources.

Safe by design:
- no secrets
- keeps existing seed links as fallback
- only writes when file content changes
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "generated" / "free_snapshot.json"
FAST_POOL = ROOT / "generated" / "fast_reality_pool.json"
OUT = ROOT / "cloudflare" / "src" / "seed_nodes.ts"
UA = "taskovpn-seed-refresh/1.0"

WHITELIST_URLS = [
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/Vless-Reality-White-Lists-Rus-Mobile.txt",
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/WHITE-CIDR-RU-checked.txt",
    # new open whitelist sources (audited 2026-12-24)
    "https://raw.githubusercontent.com/zieng2/wl/main/vless_lite.txt",
    "https://raw.githubusercontent.com/zieng2/wl/main/vless_universal.txt",
    "https://raw.githubusercontent.com/NullCoreDeveloper/cyberportal-mirror/master/cp-042.txt",
]


def _fetch_text(url: str, timeout: float = 10.0) -> str:
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read(2 * 1024 * 1024).decode("utf-8", errors="ignore")


def _extract_vless_links(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("vless://"):
            out.append(line)
    return out


def _load_json_links(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    links = data.get("links") if isinstance(data, dict) else None
    if not isinstance(links, list):
        return []
    out = []
    for x in links:
        if isinstance(x, str) and x.startswith("vless://"):
            out.append(x.strip())
    return out


def _load_existing_seed() -> tuple[list[str], list[str]]:
    if not OUT.exists():
        return [], []
    text = OUT.read_text(encoding="utf-8", errors="ignore")
    def grab(name: str) -> list[str]:
        m = re.search(rf"export const {re.escape(name)}: string\[] = \[(.*?)\];", text, re.S)
        if not m:
            return []
        return re.findall(r"`(vless://[^`]+)`", m.group(1))
    return grab("SEED_WHITELIST_LINKS"), grab("SEED_GENERAL_LINKS")


def _endpoint_key(link: str) -> str:
    """Real endpoint dedupe key: host:port (fallback to full link without remark)."""
    try:
        u = urlsplit(link.strip())
        host = (u.hostname or "").strip().lower()
        port = str(u.port or 443)
        if host:
            return f"{host}:{port}"
    except Exception:
        pass
    return link.split("#", 1)[0].strip().lower()


def _dedupe_keep_order(links: list[str], limit: int) -> list[str]:
    seen = set()
    out = []
    for link in links:
        key = link.strip()
        if not key.startswith("vless://"):
            continue
        ep = _endpoint_key(key)
        if not ep or ep in seen:
            continue
        seen.add(ep)
        out.append(key)
        if len(out) >= limit:
            break
    return out


def _ts_array(name: str, links: list[str]) -> str:
    body = ",\n".join("  `" + link.replace("\\", "\\\\").replace("`", "\\`") + "`" for link in links)
    return f"export const {name}: string[] = [\n{body},\n];"


def main() -> int:
    old_white, old_general = _load_existing_seed()

    whitelist: list[str] = []
    for url in WHITELIST_URLS:
        try:
            whitelist.extend(_extract_vless_links(_fetch_text(url)))
        except Exception as e:
            print(f"WARN: whitelist fetch failed: {url} ({e})")

    general: list[str] = []
    general.extend(_load_json_links(FAST_POOL))
    general.extend(_load_json_links(SNAPSHOT))

    # Fallback to existing seed when fresh data is unavailable.
    whitelist = _dedupe_keep_order(whitelist + old_white, 40)
    general = _dedupe_keep_order(general + old_general, 120)

    if not whitelist or not general:
        print("ERROR: no seed data available")
        return 1

    content = (
        "/**\n"
        " * Bundled seed VLESS Reality nodes (no network).\n"
        " * Used as cold-cache fallback so subscription always has full profile set.\n"
        " * Auto-refreshed by .github/workflows/refresh-seed-nodes.yml (daily).\n"
        " */\n"
        + _ts_array("SEED_WHITELIST_LINKS", whitelist)
        + "\n\n"
        + _ts_array("SEED_GENERAL_LINKS", general)
        + "\n"
    )

    old = OUT.read_text(encoding="utf-8", errors="ignore") if OUT.exists() else ""
    if old == content:
        print("seed_nodes.ts unchanged")
        return 0

    OUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"seed_nodes.ts updated: whitelist={len(whitelist)} general={len(general)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
