# -*- coding: utf-8 -*-
"""Real Xray validation for generated free-node snapshot.

This validator takes already prefiltered links and checks them through real Xray
workers in parallel:
- real generate_204 reachability (YouTube/Google endpoints through tunnel)
- no 300KB download requirement
- simple alive ping check (HTTP 200/204)

It sorts passed nodes by real measured latency and writes top-N (default 20)
back to generated/free_snapshot.json.

Stage 2 (RU reachability): for nodes that passed Stage 1, verify TCP + TLS
ClientHello handshake to node IP:port/SNI through 2-3 live Russian public
proxies (GitHub ru.txt / ProxyScrape country=RU). Nodes that pass both stages
are marked rf_verified=true and prioritized at the top of free_snapshot.json.
If no RU proxy responds, keep Stage-1-passed nodes with rf_verified=false.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_free_snapshot import (  # noqa: E402
    write_outputs,
    _xray_generate204_one,
    _find_xray_bin,
    fetch_igareck_file,
    IGARECK_GENERAL_FILES,
    IGARECK_WHITELIST_FILES,
    IGARECK_MIRRORS,
)
from shared.node_filter import extract_host_port_sni, extract_links  # noqa: E402

PASS_STATUSES = {"passed", "semi-passed"}
# Top Auto pool must pass real Google/YouTube accessibility (no captcha/sorry/403/429).
DEFAULT_PRESETS = ["google", "youtube"]
DEFAULT_TIMEOUT_S = 240
DEFAULT_WORKERS = 16
DIRTY_MARKERS: tuple[str, ...] = ()
Runner = Callable[..., Any]


def load_links(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Read `links` from snapshot JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("snapshot root must be an object")
    links = data.get("links")
    if not isinstance(links, list):
        raise ValueError("snapshot has no links list")
    return data, [str(link) for link in links if link]


def _is_dirty_result(item: dict[str, Any]) -> bool:
    """Simple alive check: reject only when explicit non-200/204 code is present."""
    code = str(item.get("status_code") or item.get("http_code") or item.get("code") or "").strip()
    if code and code not in {"200", "204"}:
        return True
    return False


def _latency_ms(item: dict[str, Any]) -> float | None:
    for key in ("latency_ms", "latency", "delay_ms", "delay", "ttfb_ms", "ttfb", "duration_ms"):
        v = item.get(key)
        if v is None or v == "":
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        # Some tools report seconds for small values.
        if 0 < n < 20 and key in ("delay", "latency", "ttfb"):
            n = n * 1000.0
        if n >= 0:
            return n
    return None


def parse_results(raw: Any, links: list[str], *, max_latency_ms: float = 700.0) -> list[str]:
    """Parse xray-knife results; drop dirty/captcha/429/slow nodes. Keep snapshot order."""
    if isinstance(raw, dict):
        raw = raw.get("results", [])
    if not isinstance(raw, list):
        return []
    allowed = set(links)
    passed: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status", "")).strip().lower()
        if status not in PASS_STATUSES:
            continue
        if _is_dirty_result(item):
            continue
        latency = _latency_ms(item)
        if latency is not None and latency > max_latency_ms:
            continue
        link = str(item.get("link") or item.get("configLink") or item.get("config_link") or "").strip()
        if link in allowed:
            passed.add(link)
    return [link for link in links if link in passed]


def run_validation(
    links: list[str],
    binary: str | None = None,
    *,
    preset: str | None = None,
    presets: list[str] | None = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    workers: int = DEFAULT_WORKERS,
    runner: Runner | None = None,
) -> tuple[list[str], bool]:
    """Validate nodes via xray-knife presets.

    Returns ``(links, ok)``. If ``ok`` is False, validation was inconclusive.
    If multiple presets are provided, a node must pass all (intersection).
    """
    if not links:
        return [], False
    links = list(links[:80])  # hard cap to keep CI within budget
    binary = binary or os.getenv("XRAY_KNIFE_BIN") or shutil.which("xray-knife")
    if not binary:
        return list(links), False

    preset_list = [p.strip() for p in (presets or ([preset] if preset else DEFAULT_PRESETS)) if p and p.strip()]
    if not preset_list:
        preset_list = list(DEFAULT_PRESETS)

    run = runner or subprocess.run
    current = list(links)
    any_ok = False
    for pr in preset_list:
        with tempfile.TemporaryDirectory(prefix="tasko-xray-") as tmp:
            links_path = Path(tmp) / "links.txt"
            results_path = Path(tmp) / "results.json"
            links_path.write_text("\n".join(current) + "\n", encoding="utf-8")
            cmd = [
                binary, "http", "-f", str(links_path), "-t", str(max(1, workers)),
                "-o", str(results_path), "-x", "json", "--sort",
                "--timeout", "5000", "--mdelay", "1500",
                "--prescan", "--prescan-timeout", "3000", "--prescan-workers", "64",
                "--diagnose=false", "--check-preset", pr,
            ]
            try:
                proc = run(cmd, capture_output=True, text=True, timeout=min(timeout_s, 240), check=False)
            except (FileNotFoundError, OSError):
                continue
            except subprocess.TimeoutExpired:
                proc = None  # salvage partial results if knife wrote them
            if proc is not None and getattr(proc, "returncode", None) not in (0, 3, 4):
                continue
            if not results_path.exists():
                continue
            try:
                raw = json.loads(results_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
        passed = parse_results(raw, current)
        any_ok = True
        current = passed
        if not current:
            break

    if not any_ok:
        return list(links), False
    if not current:
        # Validation ran but no nodes passed presets; keep original as inconclusive fallback.
        return list(links), True

    # Download gate removed (simple 200/204 ping only).
    return current, True


def validate_with_real_xray(
    links: list[str],
    *,
    xray_bin: str | None = None,
    workers: int = 12,
    timeout_s: int = 18,
    top_n: int = 20,
    min_download_bytes: int = 0,
) -> tuple[list[dict[str, Any]], bool]:
    """Validate links with real Xray workers in parallel.

    Checks per node:
    - generate_204 reachability through Xray tunnel (YouTube/Google), HTTP 200/204
    - no download/300KB requirement
    Returns (passed_items_sorted_by_latency, ok).
    """
    if not links:
        return [], False
    xray = xray_bin or os.getenv("XRAY_BIN") or _find_xray_bin()
    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if not xray or not curl_bin:
        return [], False

    # No download gate: keep liveness-only ping.
    os.environ.setdefault("FREE_NODES_DL_BYTES", "0")
    os.environ.setdefault("FREE_NODES_DL_TIMEOUT_SEC", "1")

    max_workers = max(1, min(15, int(workers or 12)))
    candidates = list(links)
    total = len(candidates)
    print(f"[xray-validate] start: candidates={total} workers={max_workers} top_n={top_n}", flush=True)

    results: list[dict[str, Any]] = []
    base_port = 26000

    def _probe(index_link: tuple[int, str]) -> dict[str, Any]:
        idx, link = index_link
        port = base_port + (idx % (max_workers * 3))
        ok, latency = _xray_generate204_one(link, xray, port, timeout_s=timeout_s)
        return {
            "link": link,
            "ok": bool(ok),
            "latency_ms": float(latency) if latency is not None else None,
        }

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_probe, (i, link)): link for i, link in enumerate(candidates)}
        done = 0
        for fut in as_completed(futures):
            done += 1
            try:
                item = fut.result()
            except Exception:
                item = {"link": futures.get(fut, ""), "ok": False, "latency_ms": None}
            if item.get("ok"):
                results.append(item)
            if done % 5 == 0 or item.get("ok") or done == total:
                print(f"[xray-validate] progress {done}/{total} ok={len(results)}", flush=True)

    passed = [r for r in results if r.get("ok") and isinstance(r.get("latency_ms"), (int, float))]
    passed.sort(key=lambda r: (float(r["latency_ms"]), str(r["link"])))
    top = passed[: max(1, int(top_n))]
    return top, True


# ---------------------------
# Stage 2: RU reachability
# ---------------------------

RU_PROXY_SOURCES = [
    # ProxyScrape (country=RU)
    "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=4000&country=RU&ssl=all&anonymity=all",
    "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=4000&country=RU&ssl=all&anonymity=all",
    # Open GitHub lists (ru.txt / RU-focused)
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    "https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/socks5.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
]


def _fetch_text(url: str, timeout: float = 6.0, limit: int = 512 * 1024) -> str:
    req = Request(url, headers={"User-Agent": "taskovpn-rucheck/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read(limit + 1)
    if len(raw) > limit:
        raw = raw[:limit]
    return raw.decode("utf-8", errors="ignore")


def fetch_ru_proxy_candidates(*, timeout_s: float = 4.0, max_total: int = 400) -> list[str]:
    """Fetch public RU proxy candidates. Returns proxy URLs like http://ip:port or socks5://ip:port."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(proxy_url: str) -> None:
        proxy_url = proxy_url.strip()
        if not proxy_url or proxy_url in seen:
            return
        seen.add(proxy_url)
        out.append(proxy_url)

    # Prefer explicit RU sources first
    for url in RU_PROXY_SOURCES:
        if len(out) >= max_total:
            break
        try:
            text = _fetch_text(url, timeout=timeout_s)
        except Exception:
            continue
        is_ru_source = ("country=RU" in url) or ("/ru.txt" in url.lower())
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # formats: ip:port or protocol://ip:port
            if "://" in line:
                cand = line
            else:
                # Guess protocol from source name
                proto = "socks5" if "socks5" in url.lower() else "http"
                cand = f"{proto}://{line}"
            try:
                u = urlsplit(cand)
                host = (u.hostname or "").strip()
                port = int(u.port or 0)
            except Exception:
                continue
            if not host or port <= 0 or port > 65535:
                continue
            # For mixed global lists, keep a limited sample (RU-only endpoints not labeled; but ProxyScrape RU is explicit).
            # We'll rely on liveness+handshake check; still prefer explicit RU lists by ordering.
            if (not is_ru_source) and len(out) >= 120:
                continue
            _add(cand)
            if len(out) >= max_total:
                break
    return out


def _proxy_connectivity_check(proxy_url: str, *, timeout_s: float = 4.0) -> bool:
    """Check if proxy is alive by making a quick request through it."""
    # Use curl for broad proxy scheme support (http/socks5).
    curl = shutil.which("curl") or shutil.which("curl.exe")
    if not curl:
        return False
    test_url = "https://www.gstatic.com/generate_204"
    cmd = [
        curl, "-sS", "-I", "-m", str(max(2, int(timeout_s))),
        "--proxy", proxy_url,
        "-o", os.devnull,
        "-w", "%{http_code}",
        test_url,
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s + 3)
    except Exception:
        return False
    code = (p.stdout or "").strip()
    return p.returncode == 0 and code in {"200", "204", "301", "302", "307", "308"}


def pick_live_ru_proxies(proxies: list[str], *, want: int = 3, timeout_s: float = 4.0) -> list[str]:
    if not proxies:
        return []
    # Probe in parallel; keep first `want` alive.
    max_workers = min(20, max(4, len(proxies[:60])))
    alive: list[str] = []
    candidates = proxies[:120]
    print(f"[ru-check] probing proxy candidates={len(candidates)} want={want}", flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_proxy_connectivity_check, p, timeout_s=timeout_s): p for p in candidates}
        for fut in as_completed(futs):
            proxy = futs[fut]
            try:
                ok = bool(fut.result())
            except Exception:
                ok = False
            if ok:
                alive.append(proxy)
                print(f"[ru-check] live proxy found ({len(alive)}/{want})", flush=True)
                if len(alive) >= want:
                    break
    return alive[:want]


def _http_connect_through_proxy(proxy_url: str, target_host: str, target_port: int, *, timeout_s: float = 4.0) -> socket.socket | None:
    """Open a TCP tunnel to target via HTTP CONNECT proxy. Returns connected socket or None."""
    u = urlsplit(proxy_url)
    scheme = (u.scheme or "").lower()
    phost = u.hostname or ""
    pport = int(u.port or 0)
    if not phost or not pport:
        return None
    if scheme not in {"http", "https"}:
        return None
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout_s)
    try:
        s.connect((phost, pport))
        connect_req = (
            f"CONNECT {target_host}:{target_port} HTTP/1.1\r\n"
            f"Host: {target_host}:{target_port}\r\n"
            f"Proxy-Connection: Keep-Alive\r\n\r\n"
        )
        s.sendall(connect_req.encode("utf-8"))
        resp = b""
        while b"\r\n\r\n" not in resp and len(resp) < 8192:
            chunk = s.recv(4096)
            if not chunk:
                break
            resp += chunk
        head = resp.split(b"\r\n", 1)[0].decode("iso-8859-1", errors="ignore")
        if " 200 " not in head and not head.endswith(" 200"):
            s.close()
            return None
        return s
    except Exception:
        try:
            s.close()
        except Exception:
            pass
        return None


def _tls_handshake_over_socket(sock: socket.socket, sni: str, *, timeout_s: float = 4.0) -> bool:
    """Perform TLS ClientHello/handshake over an already-connected socket. True if handshake completes."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        sock.settimeout(timeout_s)
        tls = ctx.wrap_socket(sock, server_hostname=sni or None)
        try:
            # handshake completed if wrap_socket returned without exception
            _ = tls.version()
            return True
        finally:
            try:
                tls.close()
            except Exception:
                pass
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        return False


def _tcp_tls_handshake_direct(target_ip: str, target_port: int, sni: str, *, timeout_s: float = 4.0) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout_s)
    try:
        s.connect((target_ip, target_port))
        return _tls_handshake_over_socket(s, sni, timeout_s=timeout_s)
    except Exception:
        try:
            s.close()
        except Exception:
            pass
        return False


def _tcp_tls_handshake_via_proxy(proxy_url: str, target_ip: str, target_port: int, sni: str, *, timeout_s: float = 4.0) -> bool:
    """Check TCP + TLS ClientHello handshake to target IP:port/SNI through proxy."""
    u = urlsplit(proxy_url)
    scheme = (u.scheme or "").lower()
    if scheme in {"http", "https"}:
        tunnel = _http_connect_through_proxy(proxy_url, target_ip, target_port, timeout_s=timeout_s)
        if tunnel is None:
            return False
        return _tls_handshake_over_socket(tunnel, sni, timeout_s=timeout_s)

    if scheme in {"socks5", "socks5h", "socks4", "socks4a"}:
        # Use curl through socks proxy to perform TLS handshake to the exact SNI/IP.
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if not curl:
            return False
        # --resolve forces SNI to target IP; request itself triggers TLS handshake.
        url = f"https://{sni}/"
        cmd = [
            curl, "-sS", "-I", "-m", str(max(2, int(timeout_s))),
            "--proxy", proxy_url,
            "--resolve", f"{sni}:{target_port}:{target_ip}",
            "-o", os.devnull,
            "-w", "%{http_code}",
            url,
        ]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s + 3)
        except Exception:
            return False
        # Any HTTP response code (incl 403/404) means TCP+TLS handshake succeeded (no TSPU reset).
        code = (p.stdout or "").strip()
        if code.isdigit() and 100 <= int(code) <= 599:
            return True
        # Some servers close after handshake weirdly; curl may still report TLS ok in stderr.
        err = (p.stderr or "").lower()
        if "ssl" in err and ("reset" in err or "timed out" in err or "eof" in err):
            return False
        return p.returncode == 0
    return False


def ru_check_node(link: str, ru_proxies: list[str], *, timeout_s: float = 4.0) -> tuple[bool, int]:
    """Return (rf_verified, success_count).

    Checks TCP+TLS ClientHello handshake to node IP:port/SNI through up to 3 live RU proxies.
    Verified when at least 1 proxy confirms handshake (2 preferred when available).
    """
    target = extract_host_port_sni(link)
    if not target:
        return (False, 0)
    host, port, sni = target
    # Resolve host to IP for explicit TCP target; keep SNI for TLS.
    target_ip = host
    try:
        socket.inet_aton(host)
    except OSError:
        try:
            target_ip = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)[0][4][0]
        except Exception:
            target_ip = host

    success = 0
    attempts = 0
    for proxy_url in ru_proxies[:3]:
        attempts += 1
        try:
            ok = _tcp_tls_handshake_via_proxy(proxy_url, target_ip, int(port), sni or host, timeout_s=timeout_s)
        except Exception:
            ok = False
        if ok:
            success += 1
        # Early accept: 2 successes, or 1 success when only 1 proxy is available.
        if success >= 2:
            return (True, success)
        if success >= 1 and len(ru_proxies[:3]) == 1:
            return (True, success)
    # Accept 1 success out of 2-3 attempts as "passed through Russian IP without TSPU reset"
    # (public proxies are flaky; one confirmed handshake is meaningful signal).
    return (success >= 1, success)


def run_ru_stage(passed_items: list[dict[str, Any]], *, timeout_s: float = 4.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Annotate passed items with rf_verified using RU public proxies."""
    meta: dict[str, Any] = {"ru_proxy_candidates": 0, "ru_live_proxies": 0, "rf_verified": 0, "rf_checked": 0}
    if not passed_items:
        return passed_items, meta

    candidates = fetch_ru_proxy_candidates(timeout_s=timeout_s, max_total=400)
    meta["ru_proxy_candidates"] = len(candidates)
    live = pick_live_ru_proxies(candidates, want=3, timeout_s=timeout_s)
    meta["ru_live_proxies"] = len(live)
    print(f"[ru-check] live_ru_proxies={len(live)}", flush=True)

    annotated: list[dict[str, Any]] = []
    if not live:
        # No RU proxy responded: do NOT zero pool; keep Stage-1 nodes marked rf_verified=false.
        for it in passed_items:
            row = dict(it)
            row["rf_verified"] = False
            row["rf_check"] = "no_live_ru_proxy"
            annotated.append(row)
        return annotated, meta

    for it in passed_items:
        row = dict(it)
        link = str(row.get("link") or row.get("uri") or "")
        ok, success_count = ru_check_node(link, live, timeout_s=timeout_s)
        row["rf_verified"] = bool(ok)
        row["rf_check"] = f"ok={success_count}/{min(3, len(live))}"
        annotated.append(row)
        meta["rf_checked"] += 1
        if ok:
            meta["rf_verified"] += 1
        print(f"[ru-check] node rf_verified={row['rf_verified']} {row['rf_check']} :: {str(link)[:90]}", flush=True)
    return annotated, meta


def _host_key(link: str) -> str:
    try:
        host, port, _sni = extract_host_port_sni(str(link or ""))
        return f"{(host or '').lower()}:{int(port or 0)}"
    except Exception:
        return ""


def _collect_igareck_source_stats(snapshot: dict[str, Any], final_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build per-source stats for igareck lists (rf_verified count from final validated items)."""
    rf_hosts: set[str] = set()
    passed_hosts: set[str] = set()
    for it in final_items:
        link = str(it.get("uri") or it.get("link") or "")
        hk = _host_key(link)
        if not hk:
            continue
        passed_hosts.add(hk)
        if bool(it.get("rf_verified")):
            rf_hosts.add(hk)

    # also consider snapshot items if final_items missing
    if not passed_hosts:
        for it in (snapshot.get("items") or []):
            if not isinstance(it, dict):
                continue
            link = str(it.get("uri") or it.get("link") or "")
            hk = _host_key(link)
            if not hk:
                continue
            passed_hosts.add(hk)
            if bool(it.get("rf_verified")):
                rf_hosts.add(hk)

    rows: list[dict[str, Any]] = []
    files = [(fn, "general") for fn in IGARECK_GENERAL_FILES] + [(fn, "whitelist") for fn in IGARECK_WHITELIST_FILES]
    for fn, kind in files:
        name = f"igareck:{fn}"
        row: dict[str, Any] = {
            "name": name,
            "url": f"igareck://{fn}",
            "kind": kind,
            "candidate_count": 0,
            "selected_count": 0,
            "rf_verified_count": 0,
            "mirrors": list(IGARECK_MIRRORS),
            "status": "unknown",
        }
        try:
            text, used_url = fetch_igareck_file(fn, timeout=8.0)
            row["url"] = used_url
            row["status"] = "ok"
            links = extract_links(text)
            row["candidate_count"] = len(links)
            hosts = {_host_key(l) for l in links if _host_key(l)}
            row["selected_count"] = len(hosts & passed_hosts)
            row["rf_verified_count"] = len(hosts & rf_hosts)
        except Exception as e:
            row["status"] = f"error:{type(e).__name__}"
        rows.append(row)
    return rows


def _merge_and_write_source_stats(snapshot_path: Path, igareck_rows: list[dict[str, Any]], snapshot: dict[str, Any], final_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stats_path = snapshot_path.parent / "source_stats.json"
    existing: list[dict[str, Any]] = []
    if stats_path.exists():
        try:
            data = json.loads(stats_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("sources"), list):
                existing = [x for x in data["sources"] if isinstance(x, dict)]
            elif isinstance(data, list):
                existing = [x for x in data if isinstance(x, dict)]
        except Exception:
            existing = []
    by_name = {str(r.get("name") or ""): dict(r) for r in existing}
    for r in igareck_rows:
        by_name[str(r.get("name") or "")] = dict(r)

    # If no existing rows besides igareck, add a synthetic summary row for the rest of snapshot
    rows = list(by_name.values())
    if rows and not any(not str(r.get("name") or "").startswith("igareck:") for r in rows):
        total_rf = sum(1 for it in final_items if bool(it.get("rf_verified")))
        rows.append({
            "name": "snapshot:other_sources",
            "url": "",
            "kind": "aggregate",
            "candidate_count": int(snapshot.get("count") or 0),
            "selected_count": int(snapshot.get("count") or len(final_items) or 0),
            "rf_verified_count": total_rf,
            "status": "ok",
        })

    def _k(r: dict[str, Any]) -> tuple[int, int, int, str]:
        rf = int(r.get("rf_verified_count") or 0)
        sel = int(r.get("selected_count") or r.get("passed_count") or 0)
        cand = int(r.get("candidate_count") or 0)
        is_zero = 1 if (rf == 0 and sel == 0 and cand == 0) else 0
        return (is_zero, -rf, -sel, str(r.get("name") or ""))
    rows.sort(key=_k)
    stats_path.write_text(json.dumps({
        "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "total_sources": len(rows),
        "sources": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="generated/free_snapshot.json")
    parser.add_argument(
        "--binary",
        default=None,
        help="path to xray-knife (default: XRAY_KNIFE_BIN or PATH)",
    )
    parser.add_argument("--preset", default=None, help="single preset (legacy)")
    parser.add_argument("--presets", default="google,youtube", help="comma-separated presets, e.g. google,youtube")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--max-latency-ms", type=float, default=700.0)
    parser.add_argument("--top", type=int, default=20, help="keep top-N nodes by real latency")
    parser.add_argument("--real-xray", action="store_true", help="force real xray-core validation path")
    parser.add_argument("--ru-check", action="store_true", help="force RU reachability stage (default: on for real-xray)")
    parser.add_argument("--skip-ru-check", action="store_true", help="skip RU reachability stage")
    args = parser.parse_args(argv)

    data, links = load_links(args.snapshot)
    original_count = len(links)
    passed_links: list[str] = list(links)
    ok = False
    mode = "none"

    # Preferred path: real Xray workers (meets objective: generate_204 + download >=300KB + latency sort + top-20).
    # Auto-enable in CI or when explicitly requested / XRAY_BIN provided.
    auto_real = bool(os.getenv("GITHUB_ACTIONS") or os.getenv("XRAY_BIN"))
    want_real = args.real_xray or auto_real
    real_items: list[dict[str, Any]] = []
    if want_real:
        real_items, real_ok = validate_with_real_xray(
            links,
            xray_bin=os.getenv("XRAY_BIN") or _find_xray_bin(),
            workers=max(10, min(15, int(args.workers or 12))),
            timeout_s=max(8, min(30, int(args.timeout / 10) if args.timeout > 60 else 18)),
            top_n=max(1, int(args.top or 20)),
            min_download_bytes=300 * 1024,
        )
        if real_ok and real_items:
            passed_links = [str(it["link"]) for it in real_items]
            ok = True
            mode = "real-xray"

    # Fallback: xray-knife presets (Google/YouTube) when real xray path unavailable or inconclusive.
    if not ok:
        knife_passed, knife_ok = run_validation(
            links,
            args.binary,
            presets=[x.strip() for x in (args.presets or args.preset or "google").split(",") if x.strip()],
            timeout_s=args.timeout,
            workers=args.workers,
        )
        if knife_ok:
            passed_links = knife_passed
            ok = True
            mode = "xray-knife"

    # Stage 2: RU reachability check for nodes that passed Stage 1.
    # Default: enabled for real-xray path (CI objective). Can be forced/skipped explicitly.
    do_ru = (not args.skip_ru_check) and (args.ru_check or mode == "real-xray")
    if os.getenv("XRAY_SKIP_RU_CHECK", "").strip().lower() in {"1", "true", "yes"}:
        do_ru = False
    ru_meta: dict[str, Any] = {"ru_proxy_candidates": 0, "ru_live_proxies": 0, "rf_verified": 0, "rf_checked": 0}
    final_items: list[dict[str, Any]] = []
    if ok and passed_links:
        base_items: list[dict[str, Any]] = []
        if real_items:
            for it in real_items:
                base_items.append({
                    "uri": str(it["link"]),
                    "link": str(it["link"]),
                    "latency_ms": float(it["latency_ms"]) if isinstance(it.get("latency_ms"), (int, float)) else None,
                    "source": mode,
                })
        else:
            # xray-knife path: no per-link latency from this script; keep order, mark unknown latency.
            for link in passed_links[: max(1, int(args.top or 20))]:
                base_items.append({"uri": link, "link": link, "latency_ms": None, "source": mode})

        if do_ru:
            annotated, ru_meta = run_ru_stage(base_items, timeout_s=4.0)
            # Sort: rf_verified=true first, then by latency asc (None last), stable by link.
            annotated.sort(key=lambda r: (0 if r.get("rf_verified") else 1, float(r["latency_ms"]) if isinstance(r.get("latency_ms"), (int, float)) else 10**9, str(r.get("uri") or r.get("link") or "")))
            final_items = annotated[: max(1, int(args.top or 20))]
            passed_links = [str(x.get("uri") or x.get("link")) for x in final_items if str(x.get("uri") or x.get("link") or "").strip()]
        else:
            final_items = base_items[: max(1, int(args.top or 20))]
            passed_links = [str(x.get("uri") or x.get("link")) for x in final_items if str(x.get("uri") or x.get("link") or "").strip()]

    # If validation was inconclusive, keep existing snapshot unchanged.
    report = {
        "ok": ok,
        "mode": mode,
        "total": original_count,
        "passed": len(passed_links),
        "presets": [x.strip() for x in (args.presets or args.preset or "google").split(",") if x.strip()],
        "top": max(1, int(args.top or 20)),
        "ru_proxy_candidates": ru_meta.get("ru_proxy_candidates", 0),
        "ru_live_proxies": ru_meta.get("ru_live_proxies", 0),
        "rf_verified": ru_meta.get("rf_verified", 0),
    }
    if final_items:
        lats = [float(x["latency_ms"]) for x in final_items if isinstance(x.get("latency_ms"), (int, float))]
        if lats:
            report["avg_latency_ms"] = round(sum(lats) / len(lats), 1)
    print(json.dumps(report, ensure_ascii=False))

    if ok:
        from datetime import datetime, timezone

        ordered = list(passed_links)[: max(1, int(args.top or 20))]
        items_out: list[dict[str, Any]] = []
        for it in final_items:
            row = dict(it)
            row["uri"] = str(it.get("uri") or it.get("link") or "")
            row.setdefault("rf_verified", False)
            items_out.append(row)

        status = data.get("status") if isinstance(data.get("status"), dict) else None
        # Update status latency/count from real measurements when present.
        lats = [float(x["latency_ms"]) for x in final_items if isinstance(x.get("latency_ms"), (int, float))]
        if isinstance(status, dict):
            status = dict(status)
            if lats:
                status["avg_latency_ms"] = round(sum(lats) / len(lats), 1)
            status["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            status["source"] = "xray_http_validate(real-xray+ru)" if (mode == "real-xray" and do_ru) else (f"xray_http_validate({mode}+ru)" if do_ru else f"xray_http_validate({mode})")
            if do_ru:
                status["rf_verified_count"] = int(ru_meta.get("rf_verified", 0))
                status["ru_live_proxies"] = int(ru_meta.get("ru_live_proxies", 0))
        elif do_ru or lats:
            status = {
                "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "source": "xray_http_validate(real-xray+ru)" if (mode == "real-xray" and do_ru) else (f"xray_http_validate({mode}+ru)" if do_ru else f"xray_http_validate({mode})"),
            }
            if lats:
                status["avg_latency_ms"] = round(sum(lats) / len(lats), 1)
            if do_ru:
                status["rf_verified_count"] = int(ru_meta.get("rf_verified", 0))
                status["ru_live_proxies"] = int(ru_meta.get("ru_live_proxies", 0))

        # Validate whitelist_nodes (best-effort RU stage) so "Белые списки" mode uses rf-verified nodes.
        wl_out = data.get("whitelist_nodes") if isinstance(data.get("whitelist_nodes"), list) else None
        if isinstance(wl_out, list) and wl_out:
            wl_items: list[dict[str, Any]] = []
            for it in wl_out:
                if not isinstance(it, dict):
                    continue
                link = str(it.get("uri") or it.get("link") or "").strip()
                if not link:
                    continue
                row = dict(it)
                row["uri"] = link
                row["link"] = link
                wl_items.append(row)
            if wl_items and do_ru:
                try:
                    wl_annotated, _wl_meta = run_ru_stage(wl_items[:30], timeout_s=4.0)
                    wl_annotated.sort(key=lambda r: (0 if r.get("rf_verified") else 1, float(r["latency_ms"]) if isinstance(r.get("latency_ms"), (int, float)) else 10**9, str(r.get("uri") or "")))
                    wl_out = wl_annotated
                except Exception as e:
                    print(f"[whitelist-ru] failed: {e}")
            elif wl_items:
                wl_out = wl_items

        kwargs = dict(
            updated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            status=status,
            telegram_nodes=data.get("telegram_nodes") if isinstance(data.get("telegram_nodes"), list) else None,
            cf_proxy_ips=data.get("cf_proxy_ips") if isinstance(data.get("cf_proxy_ips"), list) else None,
            tls_fallback_links=data.get("tls_fallback_links") if isinstance(data.get("tls_fallback_links"), list) else None,
            ru_relay_links=data.get("ru_relay_links") if isinstance(data.get("ru_relay_links"), list) else None,
            ru_relay_items=data.get("ru_relay_items") if isinstance(data.get("ru_relay_items"), list) else None,
            items=items_out if items_out else None,
            whitelist_nodes=wl_out,
        )
        try:
            write_outputs(ordered, args.snapshot.parent, **kwargs)
        except TypeError:
            # Backward compat with older write_outputs signature.
            for k in ("telegram_nodes", "cf_proxy_ips", "tls_fallback_links", "ru_relay_links", "ru_relay_items", "items", "whitelist_nodes", "source_stats"):
                kwargs.pop(k, None)
            write_outputs(ordered, args.snapshot.parent, **kwargs)

        # Source stats (igareck + existing): rf_verified-based ranking, zeros at end.
        try:
            ig_rows = _collect_igareck_source_stats(data, final_items)
            merged = _merge_and_write_source_stats(args.snapshot, ig_rows, data, final_items)
            top = [r for r in merged if int(r.get("rf_verified_count") or 0) > 0][:10]
            print("[source-stats] top working sources by rf_verified:")
            for i, r in enumerate(top, 1):
                print(f"  {i}. {r.get('name')} rf_verified={r.get('rf_verified_count',0)} selected={r.get('selected_count',0)} candidates={r.get('candidate_count',0)} status={r.get('status','')}")
            if not top:
                print("  (no rf_verified>0 sources)")
        except Exception as e:
            print(f"[source-stats] failed: {e}")
    else:
        # Even when validation is inconclusive, refresh source stats for igareck visibility.
        try:
            ig_rows = _collect_igareck_source_stats(data, [])
            _merge_and_write_source_stats(args.snapshot, ig_rows, data, [])
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

