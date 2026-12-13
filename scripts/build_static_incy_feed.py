import json
import pathlib
from urllib.parse import urlsplit, urlunsplit, quote, parse_qsl

ROOT = pathlib.Path(__file__).resolve().parents[1]
SNAP = ROOT / "generated" / "free_snapshot.json"
OUT = ROOT / "sub" / "incy.txt"

NAMES = [
    "⚡ Auto (быстрый старт)",
    "✈️ Только Telegram",
    "🛡️ Режим строгой сети",
    "🐢 Резервный путь (каскадный)",
    "🚀 Прямой доступ (RU)",
]


def rename(link: str, name: str) -> str:
    try:
        p = urlsplit(link)
        frag = quote(name, safe="")
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, frag))
    except Exception:
        base = link.split("#", 1)[0]
        return base + "#" + quote(name, safe="")


def pick_links(data):
    links = [str(x).strip() for x in (data.get("links") or []) if str(x).strip().startswith("vless://")]
    out = []
    seen = set()
    for l in links:
        k = l.split("#", 1)[0]
        if k in seen:
            continue
        seen.add(k)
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
            "settings": {"vnext": [{"address": host, "port": int(port), "users": [{"id": uuid, "encryption": "none", **({"flow": flow} if flow else {})}]}]},
            "streamSettings": {"network": net, "security": sec},
        }
        if sec == "reality":
            out["streamSettings"]["realitySettings"] = {"show": False, "fingerprint": fp, "serverName": sni, "publicKey": pbk, "shortId": sid, "spiderX": q.get("spx") or "/"}
        elif sec == "tls":
            out["streamSettings"]["tlsSettings"] = {"serverName": sni, "allowInsecure": False, "fingerprint": fp}
        if net == "ws":
            out["streamSettings"]["wsSettings"] = {"path": q.get("path") or "/", "headers": {"Host": q.get("host") or sni}}
        return out
    except Exception:
        return None


def tg_config(proxy_link: str):
    proxy = build_vless_outbound(proxy_link, "tg-proxy")
    if not proxy:
        return None
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [proxy, {"tag": "direct", "protocol": "freedom"}, {"tag": "block", "protocol": "blackhole"}],
        "observatory": {"subjectSelector": ["tg-proxy"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"type": "field", "ip": ["91.108.4.0/22", "91.108.8.0/22", "91.108.12.0/22", "91.108.16.0/22", "91.108.20.0/22", "91.108.56.0/22", "149.154.160.0/20", "185.76.151.0/24"], "outboundTag": "tg-proxy"},
            {"type": "field", "domain": ["domain:telegram.org", "domain:t.me", "domain:tdesktop.com", "domain:telegra.ph", "domain:telegram.me", "domain:telesco.pe", "domain:tg.dev"], "outboundTag": "tg-proxy"},
            {"type": "field", "network": "tcp,udp", "outboundTag": "direct"},
        ]},
    }


def direct_ru_config():
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [
            {"tag": "direct-clean", "protocol": "freedom", "settings": {}},
            {"tag": "direct", "protocol": "freedom", "settings": {"fragment": {"packets": "tlshello", "length": "10-20", "interval": "3-10", "maxSplit": "100"}, "noises": [{"type": "rand", "packet": "10-20", "delay": "5-15"}]}},
        ],
        "observatory": {"subjectSelector": ["direct", "direct-clean"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"type": "field", "domain": ["domain:ru", "domain:xn--p1ai", "domain:su", "domain:gosuslugi.ru", "domain:sberbank.ru", "domain:tinkoff.ru", "domain:tbank.ru", "domain:vtb.ru", "domain:alfabank.ru", "domain:yandex.ru", "domain:vk.com"], "outboundTag": "direct-clean"},
            {"type": "field", "network": "tcp,udp", "outboundTag": "direct"},
        ]},
    }


def reserve_config(proxy_link: str):
    # Static fallback reserve: simple 2-hop (zapret-desync -> proxy). Full 3-hop with WARP is built by worker when WARP is configured.
    proxy = build_vless_outbound(proxy_link, "cdn-bridge")
    if not proxy:
        return None
    proxy["streamSettings"] = proxy.get("streamSettings") or {}
    proxy["streamSettings"]["sockopt"] = {"dialerProxy": "zapret-desync"}
    zapret = {"tag": "zapret-desync", "protocol": "freedom", "settings": {"fragment": {"packets": "tlshello", "length": "1-3", "interval": "5-15"}, "noises": [{"type": "rand", "packet": "10-20", "delay": "5-15"}]}}
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [],
        "outbounds": [zapret, proxy, {"tag": "direct", "protocol": "freedom"}],
        "observatory": {"subjectSelector": ["cdn-bridge"], "probeURL": "https://cp.cloudflare.com/generate_204", "probeInterval": "1m"},
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "network": "tcp,udp", "outboundTag": "cdn-bridge"}]},
    }


def main():
    data = json.loads(SNAP.read_text(encoding="utf-8")) if SNAP.exists() else {}
    links = pick_links(data)
    best = links[0] if links else ""
    second = links[1] if len(links) > 1 else best
    out = []
    if best:
        out.append(rename(best, NAMES[0]))
    tg = tg_config(best) if best else None
    out.append((json.dumps(tg, ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[1]) if tg else (rename(best, NAMES[1]) if best else ""))
    if second:
        out.append(rename(second, NAMES[2]))
    elif best:
        out.append(rename(best, NAMES[2]))
    res = reserve_config(best) if best else None
    out.append((json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[3]) if res else (rename(best, NAMES[3]) if best else ""))
    out.append(json.dumps(direct_ru_config(), ensure_ascii=False, separators=(",", ":")) + "#" + NAMES[4])
    out = [x for x in out if x]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out[:5]) + ("\n" if out else ""), encoding="utf-8")
    print(f"profiles={len(out[:5])} out={OUT}")


if __name__ == "__main__":
    main()
