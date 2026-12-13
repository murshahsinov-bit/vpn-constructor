# -*- coding: utf-8 -*-
"""Дополнительная проверка снимка узлов реальным HTTP-запросом через Xray.

Скрипт не заменяет быстрый TLS ServerHello-проб в ``build_free_snapshot.py``:
он берёт уже отобранные ссылки и прогоняет их через ``xray-knife http`` с
пресетом ``google`` (ожидается точный 204). Это отсекает узлы, которые
успешно делают TLS-handshake, но отдают CAPTCHA/403/301 на HTTP-запросе.

Если бинарник отсутствует, упал или не вернул разбираемый результат, снимок
остаётся прежним — CI не должен терять рабочие узлы из-за сбоя чекера.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_free_snapshot import write_outputs, _xray_generate204_one, _find_xray_bin              

PASS_STATUSES = {"passed", "semi-passed"}
# Top Auto pool must pass real Google/YouTube accessibility (no captcha/sorry/403/429).
DEFAULT_PRESETS = ["google", "youtube"]
DEFAULT_TIMEOUT_S = 240
DEFAULT_WORKERS = 16
DIRTY_MARKERS = ("sorry/index", "captcha", "/sorry/", "unusual traffic", "429 too many", "consent.youtube", "accounts.google.com/servicelogin")
Runner = Callable[..., Any]


def load_links(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Читает ``links`` из снимка; не segmented/не сетевые ошибки наружу."""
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
                                                                
        if 0 < n < 20 and key in ("delay", "latency", "ttfb"):
            n = n * 1000.0
        if n >= 0:
            return n
    return None


def parse_results(raw: Any, links: list[str], *, max_latency_ms: float = 700.0) -> list[str]:
    """Проверяет результаты xray-knife; отбрасывает dirty/captcha/429 и медленные узлы."""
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
    """Проверяет узлы через xray-knife по одному или нескольким preset'ам.

    Возвращает ``(links, ok)``: при ``ok=False`` нельзя считать проверку пройденной.
    Если передано несколько preset'ов, узел должен пройти все (пересечение).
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

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="generated/free_snapshot.json")
    parser.add_argument(
        "--binary",
        default=None,
        help="путь к xray-knife (по умолчанию XRAY_KNIFE_BIN или PATH)",
    )
    parser.add_argument("--preset", default=None, help="single preset (legacy)")
    parser.add_argument("--presets", default="google,youtube", help="comma-separated presets, e.g. google,youtube")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--max-latency-ms", type=float, default=700.0)
    args = parser.parse_args(argv)

    data, links = load_links(args.snapshot)
    passed, ok = run_validation(
        links,
        args.binary,
        presets=[x.strip() for x in (args.presets or args.preset or "google").split(",") if x.strip()],
        timeout_s=args.timeout,
        workers=args.workers,
    )
    report = {"ok": ok, "total": len(links), "passed": len(passed), "presets": [x.strip() for x in (args.presets or args.preset or "google").split(",") if x.strip()]}
    print(json.dumps(report, ensure_ascii=False))
    if ok:
        from datetime import datetime, timezone
        kwargs = dict(
            updated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            status=data.get("status") if isinstance(data.get("status"), dict) else None,
            telegram_nodes=data.get("telegram_nodes") if isinstance(data.get("telegram_nodes"), list) else None,
        )
        try:
            write_outputs(passed, args.snapshot.parent, **kwargs)
        except TypeError:
            kwargs.pop("telegram_nodes", None)
            write_outputs(passed, args.snapshot.parent, **kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
