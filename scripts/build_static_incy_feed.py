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

    # Emit 5 valid vless:// URIs (INCY iOS imports all of them; Android also can import).
    out = [
        make_vless_variant(base, NAMES[0], {"fp": "chrome", "alpn": "http/1.1", "_mode": "auto"}),
        make_vless_variant(base, NAMES[1], {"fp": "chrome", "alpn": "http/1.1", "_mode": "tg"}),
        make_vless_variant(strict_base, NAMES[2], {"fp": "chrome", "alpn": "http/1.1", "_mode": "strict"}),
        make_vless_variant(reserve_base, NAMES[3], {"fp": "ios", "alpn": "h2,http/1.1", "_mode": "reserve"}),
        make_vless_variant(base, NAMES[4], {"fp": "randomized", "alpn": "http/1.1", "_mode": "direct"}),
    ]

    # Safety: unique keys (avoid INCY dedupe issues) - keep as-is since params differ.
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(out[:5]) + ("\n" if out else "")
    OUT.write_text(body, encoding="utf-8")
    meta = {
        "profiles": len(out[:5]),
        "source": "scripts/build_static_incy_feed.py",
        "out": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "format": "vless-only",
        "notes": "5 vless:// URI profiles for INCY iOS + static jsDelivr. Unique fp/path mode per profile; base prefers Alwaysdata priority gateway.",
    }
    (ROOT / "generated" / "incy_feed_template.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"profiles={len(out[:5])} out={OUT}")


if __name__ == "__main__":
    main()
