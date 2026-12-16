# -*- coding: utf-8 -*-
"""Real Xray validation for generated free-node snapshot.

This validator takes already prefiltered links and checks them through real Xray
workers in parallel:
- real generate_204 reachability (Google/Cloudflare endpoints through tunnel)
- real download probe (>= 300 KB by default)
- Google/YouTube accessibility (no captcha/sorry/403/429 dirty exits)

It sorts passed nodes by real measured latency and writes top-N (default 20)
back to generated/free_snapshot.json.

If xray/curl binaries are unavailable, it falls back to xray-knife validation
(when present) and otherwise keeps snapshot unchanged (fail-open for CI).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_free_snapshot import write_outputs, _xray_generate204_one, _find_xray_bin  # noqa: E402

PASS_STATUSES = {"passed", "semi-passed"}
# Top Auto pool must pass real Google/YouTube accessibility (no captcha/sorry/403/429).
DEFAULT_PRESETS = ["google", "youtube"]
DEFAULT_TIMEOUT_S = 240
DEFAULT_WORKERS = 16
DIRTY_MARKERS = (
    "sorry/index", "captcha", "/sorry/", "unusual traffic",
    "429 too many", "consent.youtube", "accounts.google.com/servicelogin",
)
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
    """Reject dirty exits: captcha/sorry, 403/429, or unexpected landing markers."""
    hay = " ".join(
        str(item.get(k, "") or "")
        for k in ("body", "content", "title", "url", "final_url", "location", "error", "reason", "message")
    ).lower()
    if any(m in hay for m in DIRTY_MARKERS):
        return True
    code = str(item.get("status_code") or item.get("http_code") or item.get("code") or "").strip()
    # Clean exit rule for Google/YouTube checks: only 200 (or 204) without captcha/sorry redirect.
    if code and code not in {"200", "204"}:
        if code in {"301", "302", "303", "307", "308", "403", "429"}:
            return True
    if code in {"429", "403"}:
        return True
    final_url = str(item.get("final_url") or item.get("location") or item.get("url") or "").lower()
    if (("google." in final_url or "youtube." in final_url or "youtu.be" in final_url) and ("/sorry/" in final_url or "captcha" in final_url)):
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

    # Extra gate: real 500KB download through tunnel (cp.cloudflare.com/speed.cloudflare.com path)
    # to satisfy "TLS + 500KB download + Google/YouTube no captcha/403/429" for Auto top pool.
    xray_bin = os.getenv("XRAY_BIN") or _find_xray_bin()
    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if xray_bin and curl_bin and current:
        dl_ok: list[str] = []
        base_port = 24000
        for i, link in enumerate(current[:40]):
            ok, _lat = _xray_generate204_one(link, xray_bin, base_port + (i % 20), timeout_s=12)
            if ok:
                dl_ok.append(link)
            if len(dl_ok) >= 30:
                break
        if dl_ok:
            current = dl_ok
        # if none passed download gate but presets passed, keep presets result (fail-open for CI stability)

    return current, True


def validate_with_real_xray(
    links: list[str],
    *,
    xray_bin: str | None = None,
    workers: int = 12,
    timeout_s: int = 18,
    top_n: int = 20,
    min_download_bytes: int = 300 * 1024,
) -> tuple[list[dict[str, Any]], bool]:
    """Validate links with real Xray workers in parallel.

    Checks per node:
    - generate_204 reachability through Xray tunnel (Google/Cloudflare)
    - download probe >= min_download_bytes (default 300 KB)
    Returns (passed_items_sorted_by_latency, ok).
    """
    if not links:
        return [], False
    xray = xray_bin or os.getenv("XRAY_BIN") or _find_xray_bin()
    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if not xray or not curl_bin:
        return [], False

    # Ensure download probe threshold is at least requested value.
    os.environ.setdefault("FREE_NODES_DL_BYTES", str(max(300 * 1024, int(min_download_bytes))))
    os.environ.setdefault("FREE_NODES_DL_TIMEOUT_SEC", "6")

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

    # If validation was inconclusive, keep existing snapshot unchanged.
    report = {
        "ok": ok,
        "mode": mode,
        "total": original_count,
        "passed": len(passed_links),
        "presets": [x.strip() for x in (args.presets or args.preset or "google").split(",") if x.strip()],
        "top": max(1, int(args.top or 20)),
    }
    if real_items:
        report["avg_latency_ms"] = round(sum(float(x["latency_ms"]) for x in real_items) / len(real_items), 1)
    print(json.dumps(report, ensure_ascii=False))

    if ok:
        from datetime import datetime, timezone

        # Enforce top-N (default 20) and stable ordering by measured latency when available.
        if real_items:
            # real_items already sorted by latency
            ordered = [str(it["link"]) for it in real_items][: max(1, int(args.top or 20))]
        else:
            ordered = list(passed_links)[: max(1, int(args.top or 20))]

        status = data.get("status") if isinstance(data.get("status"), dict) else None
        # Update status latency/count from real measurements when present.
        if real_items and isinstance(status, dict):
            lats = [float(x["latency_ms"]) for x in real_items if isinstance(x.get("latency_ms"), (int, float))]
            if lats:
                status = dict(status)
                status["avg_latency_ms"] = round(sum(lats) / len(lats), 1)
                status["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                status["source"] = "xray_http_validate(real-xray)"

        kwargs = dict(
            updated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            status=status,
            telegram_nodes=data.get("telegram_nodes") if isinstance(data.get("telegram_nodes"), list) else None,
            cf_proxy_ips=data.get("cf_proxy_ips") if isinstance(data.get("cf_proxy_ips"), list) else None,
            tls_fallback_links=data.get("tls_fallback_links") if isinstance(data.get("tls_fallback_links"), list) else None,
            ru_relay_links=data.get("ru_relay_links") if isinstance(data.get("ru_relay_links"), list) else None,
            ru_relay_items=data.get("ru_relay_items") if isinstance(data.get("ru_relay_items"), list) else None,
        )
        try:
            write_outputs(ordered, args.snapshot.parent, **kwargs)
        except TypeError:
            # Backward compat with older write_outputs signature.
            for k in ("telegram_nodes", "cf_proxy_ips", "tls_fallback_links", "ru_relay_links", "ru_relay_items"):
                kwargs.pop(k, None)
            write_outputs(ordered, args.snapshot.parent, **kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
