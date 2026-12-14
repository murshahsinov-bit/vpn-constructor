import json
import os
import pathlib
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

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

AI_DNS_DOMAINS = [
    "domain:chatgpt.com",
    "domain:openai.com",
    "domain:oaistatic.com",
    "domain:oaiusercontent.com",
    "domain:gemini.google.com",
    "domain:generativelanguage.googleapis.com",
    "domain:claude.ai",
    "domain:anthropic.com",
    "domain:copilot.microsoft.com",
    "domain:grok.com",
    "domain:x.ai",
]

RU_DNS_DOMAINS = [
    "domain:ru",
    "domain:xn--p1ai",
    "domain:su",
    "domain:gosuslugi.ru",
    "domain:sberbank.ru",
    "domain:tinkoff.ru",
    "domain:tbank.ru",
    "domain:vtb.ru",
    "domain:alfabank.ru",
    "domain:yandex.ru",
    "domain:vk.com",
]

TELEGRAM_DOMAINS = [
    "domain:telegram.org",
    "domain:t.me",
    "domain:tdesktop.com",
    "domain:telegra.ph",
    "domain:telegram.me",
    "domain:telesco.pe",
    "domain:tg.dev",
    "domain:cdn-telegram.org",
]

TELEGRAM_IPS = [
    "91.108.4.0/22",
    "91.108.8.0/22",
    "91.108.12.0/22",
    "91.108.16.0/22",
    "91.108.20.0/22",
    "91.108.56.0/22",
    "149.154.160.0/20",
    "185.76.151.0/24",
]


def smart_dns():
    servers = [
        {
            "address": "https://77.88.8.8/dns-query",
            "domains": RU_DNS_DOMAINS,
            "skipFallback": True,
            "queryStrategy": "UseIPv4",
        },
    ]
    for address in (
        "https://dns.dns-ai.ru/dns-query",
        "https://xbox-dns.ru/dns-query",
        "https://dns.comms.one/dns-query",
    ):
        servers.append(
            {
                "address": address,
                "domains": AI_DNS_DOMAINS,
                "skipFallback": True,
                "queryStrategy": "UseIPv4",
            }
        )
    servers.append({"address": "https://1.1.1.1/dns-query", "queryStrategy": "UseIPv4"})
    servers.append({"address": "localhost"})
    return {"servers": servers}


def rename(link: str, name: str) -> str:
    try:
        p = urlsplit(link)
        frag = quote(name, safe="")
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, frag))
    except Exception:
        base = link.split("#", 1)[0]
        return base + "#" + quote(name, safe="")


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


def pick_links(data):
    links = [str(x).strip() for x in (data.get("links") or []) if str(x).strip().startswith("vless://")]
    out = []
    seen = set()
    for l in links:
        if is_placeholder(l):
            continue
        k = l.split("#", 1)[0]
        if k in seen:
            continue
        seen.add(k)
        out.append(l)
    return out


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


def build_vless_outbound(link: str, tag: str):
    try:
        p = urlsplit(link)
        uuid = p.username or ""
        host = p.hostname or ""
        port = p.port or 443
        q = dict(parse_qsl(p.query, keep_blank_values=True))
        net = (q.get("type") or q.get("net") or "tcp").lower()
        sec = (q.get("security") or "reality").lower()
        sni = q.get("sni") or q.get("host") or host
        fp = q.get("fp") or "chrome"
        pbk = q.get("pbk") or ""
        sid = q.get("sid") or ""
        flow = q.get("flow") or ""
        out = {
            "tag": tag,
            "protocol": "vless",
            "settings": {
                "vnext": [
                    {
                        "address": host,
                        "port": int(port),
                        "users": [{"id": uuid, "encryption": "none", **({"flow": flow} if flow else {})}],
                    }
                ]
            },
            "streamSettings": {"network": net, "security": sec},
        }
        if sec == "reality":
            out["streamSettings"]["realitySettings"] = {
                "show": False,
                "fingerprint": fp,
                "serverName": sni,
                "publicKey": pbk,
                "shortId": sid,
                "spiderX": q.get("spx") or "/",
            }
        elif sec == "tls":
            out["streamSettings"]["tlsSettings"] = {"serverName": sni, "allowInsecure": False, "fingerprint": fp}
        if net == "ws":
            out["streamSettings"]["wsSettings"] = {"path": q.get("path") or "/", "headers": {"Host": q.get("host") or sni}}
        return out
    except Exception:
        return None


def with_meta(cfg: dict, name: str) -> dict:
    cfg["remarks"] = name
    cfg["ps"] = name
    return cfg


def tg_config(proxy_link: str):
    proxy = build_vless_outbound(proxy_link, "tasko-tg-proxy")
    if not proxy:
        return None
    return with_meta({
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [proxy, {"tag": "direct", "protocol": "freedom"}, {"tag": "block", "protocol": "blackhole"}],
        "observatory": {"subjectSelector": ["tasko-tg-proxy"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {
            "domainStrategy": "AsIs",
            "rules": [
                {"type": "field", "ip": TELEGRAM_IPS, "outboundTag": "tasko-tg-proxy"},
                {"type": "field", "domain": TELEGRAM_DOMAINS, "outboundTag": "tasko-tg-proxy"},
                {"type": "field", "network": "tcp,udp", "outboundTag": "direct"},
            ],
        },
    }, NAMES[1])


def strict_config(proxy_link: str):
    """Strict network mode: zapret tlshello fragment + stable bridge/proxy.
    Uses provided node (public Reality when available, else Alwaysdata bridge)."""
    proxy = build_vless_outbound(proxy_link, "tasko-strict-proxy")
    if not proxy:
        return None
    proxy["streamSettings"] = proxy.get("streamSettings") or {}
    proxy["streamSettings"]["sockopt"] = {"dialerProxy": "zapret-desync"}
    zapret = {
        "tag": "zapret-desync",
        "protocol": "freedom",
        "settings": {
            "fragment": {"packets": "tlshello", "length": "1-3", "interval": "2-8", "maxSplit": "100"},
            "noises": [
                {"type": "rand", "packet": "10-20", "delay": "2-8"},
                {"type": "rand", "packet": "20-40", "delay": "5-15"},
            ],
        },
    }
    return with_meta({
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [zapret, proxy, {"tag": "direct", "protocol": "freedom"}],
        "observatory": {"subjectSelector": ["tasko-strict-proxy"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "network": "tcp,udp", "outboundTag": "tasko-strict-proxy"}]},
    }, NAMES[2])


def direct_ru_config(proxy_link: str | None = None):
    """Direct mode for RU sites/AI, but Telegram goes through working proxy (Alwaysdata) when available."""
    outbounds = [
        {"tag": "direct-clean", "protocol": "freedom", "settings": {}},
        {
            "tag": "direct",
            "protocol": "freedom",
            "settings": {
                "fragment": {"packets": "tlshello", "length": "10-20", "interval": "3-10", "maxSplit": "100"},
                "noises": [{"type": "rand", "packet": "10-20", "delay": "5-15"}],
            },
        },
    ]
    rules = [{"type": "field", "domain": RU_DNS_DOMAINS, "outboundTag": "direct-clean"}]
    subject = ["direct", "direct-clean"]
    proxy = build_vless_outbound(proxy_link, "tasko-proxy") if proxy_link else None
    if proxy:
        outbounds.insert(0, proxy)
        rules.insert(0, {"type": "field", "ip": TELEGRAM_IPS, "outboundTag": "tasko-proxy"})
        rules.insert(1, {"type": "field", "domain": TELEGRAM_DOMAINS, "outboundTag": "tasko-proxy"})
        subject = ["tasko-proxy", "direct", "direct-clean"]
    rules.append({"type": "field", "network": "tcp,udp", "outboundTag": "direct"})
    return with_meta({
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "dns": smart_dns(),
        "outbounds": outbounds,
        "observatory": {"subjectSelector": subject, "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }, NAMES[4])


def reserve_config(proxy_link: str):
    # Static fallback reserve: simple 2-hop (zapret-desync -> proxy). Full 3-hop with WARP is built by worker when WARP is configured.
    proxy = build_vless_outbound(proxy_link, "tasko-reserve-proxy")
    if not proxy:
        return None
    proxy["streamSettings"] = proxy.get("streamSettings") or {}
    proxy["streamSettings"]["sockopt"] = {"dialerProxy": "zapret-desync"}
    zapret = {
        "tag": "zapret-desync",
        "protocol": "freedom",
        "settings": {"fragment": {"packets": "tlshello", "length": "1-3", "interval": "5-15"}, "noises": [{"type": "rand", "packet": "10-20", "delay": "5-15"}]},
    }
    return with_meta({
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [zapret, proxy, {"tag": "direct", "protocol": "freedom"}],
        "observatory": {"subjectSelector": ["tasko-reserve-proxy"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "network": "tcp,udp", "outboundTag": "tasko-reserve-proxy"}]},
    }, NAMES[3])


def main():
    data = json.loads(SNAP.read_text(encoding="utf-8")) if SNAP.exists() else {}
    links = pick_links(data)
    emergency = pick_emergency(data)
    priority = pick_priority_link()
    # Only real, non-placeholder nodes may own the "Auto"/"Telegram" slots. When the
    # free pool is empty the Cloudflare Worker bridge (live by construction) takes over.
    pool = links + [l for l in emergency if l.split("#", 1)[0] not in {x.split("#", 1)[0] for x in links}]
    best = priority or (pool[0] if pool else "")
    second = pool[1] if len(pool) > 1 else (pool[0] if pool else best)
    bridge = emergency[0] if emergency else (best if best else "")
    out = []
    if best:
        out.append(rename(best, NAMES[0]))

    tg = tg_config(best) if best else None
    out.append((json.dumps(tg, ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[1]) if tg else (rename(best, NAMES[1]) if best else ""))

    # Strict mode: prefer public Reality node when available; else fallback to Alwaysdata bridge.
    strict_proxy = second if links else (bridge or best)
    strict = strict_config(strict_proxy) if strict_proxy else None
    out.append((json.dumps(strict, ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[2]) if strict else (rename(second or best, NAMES[2]) if (second or best) else ""))

    res = reserve_config(bridge or best) if (bridge or best) else None
    out.append((json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[3]) if res else (rename(best, NAMES[3]) if best else ""))

    out.append(json.dumps(direct_ru_config(bridge or best), ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[4])
    out = [x for x in out if x]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(out[:5]) + ("\n" if out else "")
    OUT.write_text(body, encoding="utf-8")
    meta = {
        "profiles": len(out[:5]),
        "source": "scripts/build_static_incy_feed.py",
        "out": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "notes": "Prebuilt 5-profile INCY feed template for Worker Cache API fast-path (<1ms CPU).",
    }
    (ROOT / "generated" / "incy_feed_template.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"profiles={len(out[:5])} out={OUT}")


if __name__ == "__main__":
    main()
