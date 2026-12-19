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
    "🚀 Прямой доступ (RU + ИИ)",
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


def rename(link: str, name: str) -> str:
    try:
        p = urlsplit(link)
        frag = quote(name, safe="")
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, frag))
    except Exception:
        base = link.split("#", 1)[0]
        return base + "#" + quote(name, safe="")


def make_vless_variant(base: str, name: str, extra: dict[str, str]) -> str:
    """Clone a vless:// link with distinct params so INCY shows 5 separate profiles."""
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


def _parse_vless_proxy(link: str) -> dict | None:
    try:
        p = urlsplit(link.strip())
        if p.scheme.lower() != "vless":
            return None
        q = dict(parse_qsl(p.query, keep_blank_values=True))
        host = p.hostname or ""
        port = p.port or 443
        uuid = p.username or ""
        security = (q.get("security") or "tls").lower()
        net = (q.get("type") or q.get("net") or "ws").lower()
        ws_path = q.get("path") or "/"
        sni = q.get("sni") or q.get("host") or host
        fp = q.get("fp") or "chrome"
        alpn = [x for x in (q.get("alpn") or "").split(",") if x]
        pbk = q.get("pbk") or ""
        sid = q.get("sid") or q.get("shortId") or ""
        spx = q.get("spx") or q.get("spiderX") or "/"
        flow = q.get("flow") or ""
        out: dict = {
            "tag": "tasko-proxy",
            "protocol": "vless",
            "settings": {"vnext": [{"address": host, "port": port, "users": [{"id": uuid, "encryption": "none", **({"flow": flow} if flow else {})}]}]},
            "streamSettings": {"network": net, "security": security},
        }
        if net == "ws":
            out["streamSettings"]["wsSettings"] = {"path": ws_path, "headers": {"Host": q.get("host") or host}}
        if security == "tls":
            tls: dict = {"serverName": sni, "fingerprint": fp, "allowInsecure": False}
            if alpn:
                tls["alpn"] = alpn
            out["streamSettings"]["tlsSettings"] = tls
        elif security == "reality":
            reality: dict = {"serverName": sni, "fingerprint": fp or "chrome", "publicKey": pbk, "shortId": sid, "spiderX": spx}
            out["streamSettings"]["realitySettings"] = reality
        return out
    except Exception:
        return None


def build_direct_ru_ai_profile(proxy_link: str, name: str) -> str:
    """Profile 5: AI+TG via proxy tunnel; RU/geoip/default direct (Russian IP preserved)."""
    ai_domains = [
        "domain:chatgpt.com", "domain:openai.com", "domain:oaistatic.com", "domain:oaiusercontent.com",
        "domain:gemini.google.com", "domain:generativelanguage.googleapis.com", "domain:aistudio.google.com",
        "domain:claude.ai", "domain:anthropic.com", "domain:grok.com", "domain:x.ai",
        "domain:copilot.microsoft.com", "domain:perplexity.ai",
    ]
    tg_domains = [
        "domain:telegram.org", "domain:t.me", "domain:tdesktop.com", "domain:telegra.ph",
        "domain:telegram.me", "domain:telesco.pe", "domain:tg.dev", "domain:cdn-telegram.org",
    ]
    tg_ips = ["91.108.4.0/22", "91.108.8.0/22", "91.108.12.0/22", "91.108.16.0/22", "91.108.20.0/22", "91.108.56.0/22", "149.154.160.0/20", "185.76.151.0/24"]
    ru_domains = [
        "domain:ru", "domain:xn--p1ai", "domain:su", "domain:gosuslugi.ru", "domain:sberbank.ru",
        "domain:tinkoff.ru", "domain:tbank.ru", "domain:vtb.ru", "domain:alfabank.ru", "domain:yandex.ru", "domain:vk.com",
    ]
    dns = {
        "servers": [
            {"address": "https://77.88.8.8/dns-query", "domains": ru_domains, "skipFallback": True, "queryStrategy": "UseIPv4"},
            {"address": "https://dns.dns-ai.ru/dns-query", "domains": ai_domains, "skipFallback": True, "queryStrategy": "UseIPv4"},
            {"address": "https://xbox-dns.ru/dns-query", "domains": ai_domains, "skipFallback": True, "queryStrategy": "UseIPv4"},
            {"address": "https://dns.comms.one/dns-query", "domains": ai_domains, "skipFallback": True, "queryStrategy": "UseIPv4"},
            {"address": "https://1.1.1.1/dns-query", "queryStrategy": "UseIPv4"},
            {"address": "localhost"},
        ]
    }
    direct = {"tag": "direct", "protocol": "freedom", "settings": {}}
    proxy = _parse_vless_proxy(proxy_link)
    outbounds = ([proxy] if proxy else []) + [direct]
    rules = []
    subject = ["direct"]
    if proxy:
        rules.append({"type": "field", "ip": tg_ips, "outboundTag": "tasko-proxy"})
        rules.append({"type": "field", "domain": tg_domains, "outboundTag": "tasko-proxy"})
        rules.append({"type": "field", "domain": ai_domains, "outboundTag": "tasko-proxy"})
        subject = ["tasko-proxy", "direct"]
    rules.append({"type": "field", "ip": ["geoip:ru", "geoip:private"], "outboundTag": "direct"})
    rules.append({"type": "field", "domain": ru_domains, "outboundTag": "direct"})
    rules.append({"type": "field", "network": "tcp,udp", "outboundTag": "direct"})
    cfg = {
        "remarks": name,
        "ps": name,
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "dns": dns,
        "outbounds": outbounds,
        "observatory": {"subjectSelector": subject, "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }
    return json.dumps(cfg, ensure_ascii=False, separators=(",", ":")) + "#" + quote(name, safe="")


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

    # Emit 5 profiles. Profile 5 is a JSON config with explicit routing rules
    # (AI+TG via proxy tunnel; RU/geoip/default direct) to satisfy routing requirements.
    direct_proxy_base = apply_cdn_bridge(base, bridge_host) if bridge_host else base
    direct_ru_json = build_direct_ru_ai_profile(direct_proxy_base, NAMES[4])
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
        make_vless_variant(base, NAMES[1], {"fp": "ios", "alpn": "http/1.1", "_mode": "tg"}),
        make_vless_variant(strict_base, NAMES[2], {"fp": "ios", "alpn": "http/1.1", "_mode": "strict"}),
        reserve_entry,
        direct_ru_json,
    ]
    if bridge_host:
        # Ensure VLESS+WS profiles 1-3 use CDN bridge (clean SNI) for mobile RF networks.
        out = [apply_cdn_bridge(out[0], bridge_host), apply_cdn_bridge(out[1], bridge_host), apply_cdn_bridge(out[2], bridge_host), out[3], out[4]]

    # Safety: unique keys (avoid INCY dedupe issues) - keep as-is since params differ.
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(out[:5]) + ("\n" if out else "")
    OUT.write_text(body, encoding="utf-8")
    meta = {
        "profiles": len(out[:5]),
        "source": "scripts/build_static_incy_feed.py",
        "out": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "format": "vless+json-profile5",
        "notes": "5 profiles for static jsDelivr fallback. Profiles 1-4 vless:// URI; profile 5 JSON with routing (AI+TG via proxy, RU/default direct). Base prefers Alwaysdata priority gateway.",
    }
    (ROOT / "generated" / "incy_feed_template.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"profiles={len(out[:5])} out={OUT}")


if __name__ == "__main__":
    main()
