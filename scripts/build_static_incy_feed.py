import json
import os
import pathlib
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

ROOT = pathlib.Path(__file__).resolve().parents[1]
SNAP = ROOT / "generated" / "free_snapshot.json"
OUT = ROOT / "sub" / "incy.txt"

NAMES = [
    "⚡ Auto · Приоритет",
    "✈️ Только Telegram",
    "🛡️ Режим строгой сети",
    "🐢 Резервный путь",
]

PLACEHOLDER_HOSTS = {"0.0.0.0", "127.0.0.1", "localhost", "::", "::1"}


def is_placeholder(link: str) -> bool:
    """Reject template/placeholder nodes that import fine but never connect."""
    try:
        p = urlsplit(link)
        host = (p.hostname or "").lower()
        uuid = (p.username or "").lower()
        if host in PLACEHOLDER_HOSTS:
            return True
        if (p.port or 0) in (2, 3, 4) and host in PLACEHOLDER_HOSTS:
            return True
        if uuid and uuid.strip("0-"):
            return False
        return bool(uuid) and set(uuid) <= {"0", "-"}
    except Exception:
        return True


def pick_priority_link() -> str:
    """Priority node from env/secret (Alwaysdata/HF/Koyeb/Render pool). Never hardcode or log the value."""
    # Support pool: PRIORITY_VLESS_POOL (comma/newline/space separated), plus single-link envs.
    pool_raw = str(os.environ.get("PRIORITY_VLESS_POOL") or "")
    seen = set()
    candidates = []
    for chunk in pool_raw.replace("\r", "\n").replace(",", "\n").replace(";", "\n").split("\n"):
        for part in chunk.split():
            link = part.strip()
            if not link.startswith("vless://") or is_placeholder(link):
                continue
            key = link.split("#", 1)[0]
            if key in seen:
                continue
            seen.add(key)
            candidates.append(link)
    for key in ("PRIORITY_VLESS_LINK", "ALWAYSDATA_PRIORITY_LINK"):
        raw = str(os.environ.get(key) or "").strip()
        if raw.startswith("vless://") and not is_placeholder(raw):
            lk = raw.split("#", 1)[0]
            if lk not in seen:
                seen.add(lk)
                candidates.append(raw)
    # Static build picks the first available (deterministic for the build). Runtime worker balances by user_id.
    return candidates[0] if candidates else ""


def _snapshot_items_map(data: dict) -> dict[str, dict]:
    items = data.get("items")
    out: dict[str, dict] = {}
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        uri = str(it.get("uri") or it.get("link") or "").strip()
        if uri:
            out.setdefault(uri, it)
    return out


def pick_links(data):
    raw = [str(x).strip() for x in (data.get("links") or []) if str(x).strip().startswith("vless://")]
    meta = _snapshot_items_map(data if isinstance(data, dict) else {})
    decorated = []
    seen = set()
    for idx, l in enumerate(raw):
        if is_placeholder(l):
            continue
        k = l.split("#", 1)[0]
        if k in seen:
            continue
        seen.add(k)
        it = meta.get(l) or {}
        rf = bool(it.get("rf_verified") is True)
        lat = it.get("latency_ms")
        try:
            lat_n = float(lat)
        except Exception:
            lat_n = 10**9
        # rf_verified=true first, then lowest latency
        decorated.append((0 if rf else 1, lat_n, idx, l))
    decorated.sort(key=lambda t: (t[0], t[1], t[2]))
    return [l for _, _, _, l in decorated]


def pick_warp_link() -> str:
    # WARP WireGuard config link (secret). Never log/print the value.
    for key in ("CF_WARP_WIREGUARD_LINKS", "CF_WARP_WIREGUARD_LINK", "WARP_WIREGUARD_LINK"):
        raw = (os.getenv(key) or "").strip()
        if not raw:
            continue
        for line in raw.replace(",", "\n").replace(";", "\n").splitlines():
            v = line.strip()
            if v.lower().startswith("wireguard://"):
                return v
    return ""


def pick_emergency(data):
    """Live Cloudflare Worker bridge found by the snapshot builder."""
    out = []
    for raw in data.get("emergency_bridges") or []:
        l = str(raw).strip()
        if not l.startswith("vless://") or is_placeholder(l):
            continue
        key = l.split("#", 1)[0]
        if key in {x.split("#", 1)[0] for x in out}:
            continue
        out.append(l)
    return out


def pick_tg_socks5(data) -> str:
    """Fresh SOCKS5 proxy for Telegram-only profile (no Alwaysdata)."""
    arr = data.get("tg_socks5") if isinstance(data, dict) else None
    if not isinstance(arr, list):
        arr = (data.get("telegram_nodes") if isinstance(data, dict) else None) or []
    best = None
    for it in arr:
        if not isinstance(it, dict):
            continue
        link = str(it.get("link") or it.get("uri") or "").strip()
        if not (link.startswith("socks5://") or link.startswith("socks://")):
            continue
        try:
            ms = float(it.get("latency_ms") or 99999)
        except Exception:
            ms = 99999
        if best is None or ms < best[0]:
            best = (ms, link)
    if not best:
        return ""
    link = best[1]
    # Normalize to socks:// for iOS/INCY import compatibility.
    if link.startswith("socks5://"):
        link = "socks://" + link[len("socks5://"):]
    return link.split("#", 1)[0] + "#" + quote("✈️ Только Telegram", safe="")


def rename(link: str, name: str) -> str:
    try:
        p = urlsplit(link)
        frag = quote(name, safe="")
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, frag))
    except Exception:
        base = link.split("#", 1)[0]
        return base + "#" + quote(name, safe="")


def make_vless_variant(base: str, name: str, extra: dict[str, str]) -> str:
    """Clone a vless:// link with distinct params so INCY shows 4 separate profiles."""
    try:
        p = urlsplit(base.strip())
        if p.scheme.lower() != "vless":
            return rename(base, name)
        q = dict(parse_qsl(p.query, keep_blank_values=True))
        # Ensure sane defaults for WS+TLS gateway links (Alwaysdata). Keep existing security if present.
        if not q.get("encryption"):
            q["encryption"] = "none"
        if not q.get("security"):
            q["security"] = "tls"
        if not (q.get("type") or q.get("net")):
            q["type"] = "ws"
        host = p.hostname or ""
        if not q.get("host"):
            q["host"] = host
        if not q.get("sni"):
            q["sni"] = host
        # Apply variant params (fp/alpn/path/mode etc.)
        for k, v in extra.items():
            q[k] = v
        # Keep path stable but make unique by mode param when path is /ws or similar.
        path = q.get("path") or "/"
        mode = extra.get("_mode")
        if mode:
            if "mode=" not in path:
                path = path + ("&" if "?" in path else "?") + "mode=" + quote(mode, safe="")
            q["path"] = path
        # Internal helper key not a URL param
        q.pop("_mode", None)
        query = urlencode(q, doseq=True)
        return urlunsplit((p.scheme, p.netloc, p.path, query, quote(name, safe="")))
    except Exception:
        return rename(base, name)


def pick_cdn_bridge_host() -> str:
    # Optional Cloudflare CDN bridge host (clean SNI). Never log the value.
    raw = str(os.environ.get("CF_CDN_BRIDGE_HOST") or "").strip()
    if not raw:
        return ""
    # Accept bare host, host:port, or URL-ish value; keep only hostname.
    try:
        if "://" in raw:
            p = urlsplit(raw)
            host = (p.hostname or "").strip()
        else:
            host = raw.split("/")[0].split(":")[0].strip()
    except Exception:
        host = raw.split("/")[0].split(":")[0].strip()
    if not host or any(c.isspace() for c in host):
        return ""
    return host


def apply_cdn_bridge(link: str, bridge_host: str) -> str:
    """Proxy a VLESS+WS link through Cloudflare CDN bridge (clean SNI)."""
    bridge_host = (bridge_host or "").strip()
    if not bridge_host:
        return link
    try:
        p = urlsplit(link.strip())
        if p.scheme.lower() != "vless":
            return link
        q = dict(parse_qsl(p.query, keep_blank_values=True))
        net = (q.get("type") or q.get("net") or "ws").lower()
        if net != "ws":
            return link
        q["encryption"] = "none"
        q["security"] = "tls"
        q["type"] = "ws"
        q["host"] = bridge_host
        q["sni"] = bridge_host
        q["fp"] = "ios"
        q["alpn"] = "http/1.1"
        if not q.get("path"):
            q["path"] = "/"
        netloc = f"{p.username}@{bridge_host}:443" if p.username else f"{bridge_host}:443"
        return urlunsplit((p.scheme, netloc, p.path or "", urlencode(q, doseq=True), p.fragment))
    except Exception:
        return link


def has_confirmed_live_links(links: list[str]) -> bool:
    # Heuristic: any non-placeholder vless link present from snapshot/pool is considered a candidate.
    # Real positive-score check is done by worker; static build uses env priority as guaranteed base.
    return len(links) > 0


def main():
    data = json.loads(SNAP.read_text(encoding="utf-8")) if SNAP.exists() else {}
    links = pick_links(data)
    emergency = pick_emergency(data)
    priority = pick_priority_link()
    pool = links + [l for l in emergency if l.split("#", 1)[0] not in {x.split("#", 1)[0] for x in links}]

    # Working gateway base: Alwaysdata priority (from env/secret) first, then emergency bridge, then pool.
    working_gateway = priority or (emergency[0] if emergency else "") or (pool[0] if pool else "")
    # "Confirmed live nodes with positive rating (score > 0)" are unknown in static build context;
    # if there is no priority/env gateway AND no pool nodes, we cannot emit working links.
    # When priority exists, always use it as base for Strict/Reserve as requested.
    confirmed_live = has_confirmed_live_links(links)

    base = working_gateway
    if not base:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text("", encoding="utf-8")
        print("profiles=0 out=%s (no base link)" % OUT)
        return

    # Strict/Reserve base: prefer working Alwaysdata gateway when no confirmed live positive-score nodes.
    strict_base = working_gateway if (not confirmed_live or priority) else (links[0] if links else working_gateway)
    reserve_base = working_gateway if (not confirmed_live or priority) else (emergency[0] if emergency else working_gateway)
    # But always ensure we have a base
    strict_base = strict_base or working_gateway
    reserve_base = reserve_base or working_gateway

    # Reserve priority: prefer WARP when configured (same intent as worker).
    # Safety: never embed WARP secret into public static feed unless explicitly opted in.
    warp_link = pick_warp_link()
    allow_warp_in_static = (os.getenv("STATIC_INCLUDE_WARP_SECRET") or "").strip() == "1"
    reserve_warp = warp_link if (warp_link and allow_warp_in_static) else ""

    # Optional CDN bridge: proxy VLESS+WS through Cloudflare CDN with clean SNI.
    bridge_host = pick_cdn_bridge_host()

    # Profile 2 (Telegram-only): fresh SOCKS5 from snapshot, else WARP, else best free node. Never Alwaysdata.
    tg_socks = pick_tg_socks5(data)
    free_base = (links[0] if links else "") or (emergency[0] if emergency else "") or ""
    if tg_socks:
        tg_entry = tg_socks
    elif reserve_warp:
        tg_entry = reserve_warp.split("#", 1)[0] + "#" + quote(NAMES[1], safe="")
    elif free_base:
        tg_entry = make_vless_variant(free_base, NAMES[1], {"fp": "ios", "alpn": "http/1.1", "_mode": "tg"})
        if bridge_host:
            tg_entry = apply_cdn_bridge(tg_entry, bridge_host)
    else:
        tg_entry = make_vless_variant(base, NAMES[1], {"fp": "ios", "alpn": "http/1.1", "_mode": "tg"})
        if bridge_host:
            tg_entry = apply_cdn_bridge(tg_entry, bridge_host)

    reserve_link = reserve_warp or reserve_base
    if reserve_warp:
        # WARP is a WireGuard link; emit as-is (private/local build only).
        reserve_entry = reserve_warp.split("#", 1)[0] + "#" + quote(NAMES[3], safe="")
    else:
        reserve_entry = make_vless_variant(reserve_link, NAMES[3], {"fp": "ios", "alpn": "http/1.1", "_mode": "reserve"})
        if bridge_host:
            reserve_entry = apply_cdn_bridge(reserve_entry, bridge_host)

    out = [
        make_vless_variant(base, NAMES[0], {"fp": "ios", "alpn": "http/1.1", "_mode": "auto"}),
        tg_entry,
        make_vless_variant(strict_base, NAMES[2], {"fp": "ios", "alpn": "http/1.1", "_mode": "strict"}),
        reserve_entry,
    ]
    if bridge_host:
        # Ensure VLESS+WS profiles 1,3 use CDN bridge (clean SNI) for mobile RF networks.
        # Profile 2 may be socks:// (do not bridge). Profile 4 may be wireguard (do not bridge).
        bridged = []
        for i, item in enumerate(out[:4]):
            if item.startswith("socks://") or item.startswith("socks5://") or item.startswith("wireguard://"):
                bridged.append(item)
            else:
                bridged.append(apply_cdn_bridge(item, bridge_host))
        out = bridged

    # Safety: unique keys (avoid INCY dedupe issues) - keep as-is since params differ.
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(out[:4]) + ("\n" if out else "")
    OUT.write_text(body, encoding="utf-8")
    meta = {
        "profiles": len(out[:4]),
        "source": "scripts/build_static_incy_feed.py",
        "out": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "format": "vless+socks+wireguard",
        "notes": "4 profiles for static jsDelivr fallback. Profile 1 vless (Auto). Profile 2 socks5/WARP/free (Telegram-only, no Alwaysdata). Profile 3 strict vless. Profile 4 reserve. Base prefers Alwaysdata priority gateway for non-TG profiles.",
    }
    (ROOT / "generated" / "incy_feed_template.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"profiles={len(out[:4])} out={OUT}")


if __name__ == "__main__":
    main()
