import json
import os
import pathlib
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

ROOT = pathlib.Path(__file__).resolve().parents[1]
SNAP = ROOT / "generated" / "free_snapshot.json"
OUT = ROOT / "sub" / "incy.txt"

NAMES = [
    "\u26a1 \u0410\u0432\u0442\u043e \u00b7 \u041b\u0443\u0447\u0448\u0438\u0439 \u0441\u0435\u0440\u0432\u0435\u0440",
    "\u26aa \u0411\u0435\u043b\u044b\u0439 \u0441\u043f\u0438\u0441\u043e\u043a (\u041c\u043e\u0431\u0438\u043b\u044c\u043d\u044b\u0439 \u0438\u043d\u0442\u0435\u0440\u043d\u0435\u0442 / \u0436\u0451\u0441\u0442\u043a\u0438\u0435 \u043e\u0433\u0440\u0430\u043d\u0438\u0447\u0435\u043d\u0438\u044f)",
    "\U0001F422 \u0420\u0435\u0437\u0435\u0440\u0432\u043d\u044b\u0439",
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


def pick_whitelist_link(data) -> str:
    """Best whitelist node (for strict mobile restrictions / white-list mode)."""
    arr = data.get("whitelist_nodes") if isinstance(data, dict) else None
    if not isinstance(arr, list):
        return ""
    best = None
    best_score = None
    for it in arr:
        if not isinstance(it, dict):
            continue
        link = str(it.get("link") or it.get("uri") or "").strip()
        if not link.startswith("vless://") or is_placeholder(link):
            continue
        rf = bool(it.get("rf_verified") is True)
        g204 = bool(it.get("g204_ok") is True)
        try:
            lat = float(it.get("latency_ms") or 99999)
        except Exception:
            lat = 99999
        port443 = 1 if (":443?" in link or ":443#" in link or link.rstrip("/").endswith(":443")) else 0
        # prefer g204_ok + port443 + rf_verified + lower latency
        score = (1 if g204 else 0, port443, 1 if rf else 0, -lat)
        if best_score is None or score > best_score:
            best_score = score
            best = link
    return best or ""


def rename(link: str, name: str) -> str:
    try:
        p = urlsplit(link)
        frag = quote(name, safe="")
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, frag))
    except Exception:
        base = link.split("#", 1)[0]
        return base + "#" + quote(name, safe="")


def make_vless_variant(base: str, name: str, extra: dict[str, str]) -> str:
    """Clone a vless:// link with distinct params so INCY shows separate profiles."""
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


def is_own_alwaysdata_link(link: str) -> bool:
    try:
        host = (urlsplit((link or "").strip()).hostname or "").lower()
        return host.endswith("alwaysdata.net")
    except Exception:
        return "alwaysdata.net" in (link or "").lower()


def apply_cdn_bridge(link: str, bridge_host: str) -> str:
    """Proxy a VLESS+WS link through Cloudflare CDN bridge (clean SNI)."""
    bridge_host = (bridge_host or "").strip()
    if not bridge_host:
        return link
    # Never rewrite external igareck nodes (they carry their own masking/params).
    if not is_own_alwaysdata_link(link):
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

    # Priority: best parsed snapshot nodes first (rf_verified + min ping), Alwaysdata only as reserve/fallback.
    parsed_primary = (links[0] if links else "") or (emergency[0] if emergency else "") or (pool[0] if pool else "")
    alwaysdata_reserve = priority or ""
    working_gateway = parsed_primary or alwaysdata_reserve
    # When no parsed nodes at all, fall back to Alwaysdata so subscription never becomes empty.
    confirmed_live = has_confirmed_live_links(links)

    base = working_gateway
    if not base:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text("", encoding="utf-8")
        print("profiles=0 out=%s (no base link)" % OUT)
        return

    # Reserve base: stable Alwaysdata gateway preferred (per Alwaysdata economy), then emergency/parsed.
    reserve_base = alwaysdata_reserve or (emergency[0] if emergency else "") or parsed_primary or working_gateway

    # Reserve priority: prefer WARP when configured (same intent as worker).
    # Safety: never embed WARP secret into public static feed unless explicitly opted in.
    warp_link = pick_warp_link()
    allow_warp_in_static = (os.getenv("STATIC_INCLUDE_WARP_SECRET") or "").strip() == "1"
    reserve_warp = warp_link if (warp_link and allow_warp_in_static) else ""

    # Optional CDN bridge: proxy VLESS+WS through Cloudflare CDN with clean SNI.
    bridge_host = pick_cdn_bridge_host()

    # Profile 2: Белые списки (Мобильный режим) — whitelist node for strict mobile restrictions.
    wl_link = pick_whitelist_link(data)
    free_base = (links[0] if links else "") or (emergency[0] if emergency else "") or base
    wl_base = wl_link or free_base
    # External igareck nodes: keep original sni/fp/alpn/path/masking; rename only.
    if wl_base and not is_own_alwaysdata_link(wl_base):
        whitelist_entry = rename(wl_base, NAMES[1])
    else:
        whitelist_entry = make_vless_variant(wl_base, NAMES[1], {"fp": "ios", "alpn": "http/1.1", "_mode": "whitelist"})

    # Reserve: best HTTP(g204)-verified igareck node (BLACK_VLESS_RUS_mobile) in original form.
    # Fallback: own Alwaysdata second path (stable). No broken /ws2 -> workers.dev bridge.
    reserve_igareck = ""
    wl_arr = data.get("whitelist_nodes") if isinstance(data, dict) else None
    if isinstance(wl_arr, list):
        # Prefer g204-verified node from BLACK_VLESS_RUS_mobile supplement; prefer port 443 and different host from whitelist.
        def _is443(lnk: str) -> bool:
            return (":443?" in lnk) or (":443#" in lnk) or lnk.rstrip("/").endswith(":443")
        def _host(lnk: str) -> str:
            try:
                return (urlsplit(lnk).hostname or "").lower()
            except Exception:
                return ""
        wl_host = _host(wl_base)
        cands = []
        for it in wl_arr:
            if not isinstance(it, dict):
                continue
            lnk = str(it.get("link") or it.get("uri") or "").strip()
            if not lnk.startswith("vless://") or is_placeholder(lnk):
                continue
            if it.get("g204_ok") is not True:
                continue
            is_black = "black_mobile" in str(it.get("source_kind") or "").lower()
            try:
                lat = float(it.get("latency_ms") or 99999)
            except Exception:
                lat = 99999
            cands.append((1 if is_black else 0, 1 if _is443(lnk) else 0, 1 if _host(lnk) != wl_host else 0, -lat, lnk))
        cands.sort(reverse=True)
        if cands:
            reserve_igareck = cands[0][4]
    if not reserve_igareck:
        # fallback: first g204-ok vless from snapshot items
        items = data.get("items") if isinstance(data, dict) else None
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict) or it.get("g204_ok") is not True:
                    continue
                lnk = str(it.get("uri") or it.get("link") or "").strip()
                if lnk.startswith("vless://") and not is_placeholder(lnk):
                    reserve_igareck = lnk
                    break

    if reserve_igareck:
        reserve_entry = rename(reserve_igareck, NAMES[2])
    elif reserve_warp:
        # WARP is a WireGuard link; emit as-is (private/local build only).
        reserve_entry = reserve_warp.split("#", 1)[0] + "#" + quote(NAMES[2], safe="")
    else:
        reserve_link = reserve_base
        if is_own_alwaysdata_link(reserve_link):
            reserve_entry = make_vless_variant(reserve_link, NAMES[2], {"fp": "ios", "alpn": "http/1.1", "_mode": "reserve"})
        else:
            reserve_entry = rename(reserve_link, NAMES[2]) if reserve_link else ""

    if is_own_alwaysdata_link(base):
        auto_entry = make_vless_variant(base, NAMES[0], {"fp": "ios", "alpn": "http/1.1", "_mode": "auto"})
    else:
        auto_entry = rename(base, NAMES[0])
    out = [
        auto_entry,
        whitelist_entry,
        reserve_entry,
    ]
    if bridge_host:
        # Ensure VLESS+WS profiles use CDN bridge (clean SNI) for mobile RF networks.
        bridged = []
        for item in out[:3]:
            if item.startswith("socks://") or item.startswith("socks5://") or item.startswith("wireguard://"):
                bridged.append(item)
            else:
                bridged.append(apply_cdn_bridge(item, bridge_host))
        out = bridged

    # Safety: unique keys (avoid INCY dedupe issues) - keep as-is since params differ.
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(out[:3]) + ("\n" if out else "")
    OUT.write_text(body, encoding="utf-8")
    meta = {
        "profiles": len(out[:3]),
        "source": "scripts/build_static_incy_feed.py",
        "out": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "format": "vless+wireguard",
        "notes": "3 profiles for static jsDelivr fallback. 1) Auto Priority (DPI masking, all-in-one). 2) White lists (Mobile mode) from whitelist_nodes for strict mobile restrictions. 3) Reserve (WARP/Alwaysdata fallback). Base prefers Alwaysdata priority gateway.",
    }
    (ROOT / "generated" / "incy_feed_template.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"profiles={len(out[:3])} out={OUT}")


if __name__ == "__main__":
    main()
