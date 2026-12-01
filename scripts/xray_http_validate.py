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

from scripts.build_free_snapshot import write_outputs  # noqa: E402

PASS_STATUSES = {"passed", "semi-passed"}
DEFAULT_PRESET = "google"
DEFAULT_TIMEOUT_S = 240
DEFAULT_WORKERS = 16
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


def parse_results(raw: Any, links: list[str]) -> list[str]:
    """Возвращает прошедшие ссылки в исходном порядке входного снимка."""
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
        link = str(
            item.get("link")
            or item.get("configLink")
            or item.get("config_link")
            or ""
        ).strip()
        if link in allowed:
            passed.add(link)
    return [link for link in links if link in passed]


def run_validation(
    links: list[str],
    binary: str | None = None,
    *,
    preset: str = DEFAULT_PRESET,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    workers: int = DEFAULT_WORKERS,
    runner: Runner | None = None,
) -> tuple[list[str], bool]:
    """Прогоняет ссылки через xray-knife.

    Возвращает ``(links, ok)``: при ``ok=False`` список не фильтруется.
    """
    if not links:
        return [], False
    binary = binary or os.getenv("XRAY_KNIFE_BIN") or shutil.which("xray-knife")
    if not binary:
        return list(links), False

    run = runner or subprocess.run
    with tempfile.TemporaryDirectory(prefix="tasko-xray-") as tmp:
        links_path = Path(tmp) / "links.txt"
        results_path = Path(tmp) / "results.json"
        links_path.write_text("\n".join(links) + "\n", encoding="utf-8")
        cmd = [
            binary,
            "http",
            "-f",
            str(links_path),
            "-t",
            str(max(1, workers)),
            "-o",
            str(results_path),
            "-x",
            "json",
            "--sort",
            "--timeout",
            "5000",
            "--mdelay",
            "1500",
            "--prescan",
            "--prescan-timeout",
            "3000",
            "--prescan-workers",
            "64",
            "--diagnose=false",
            "--check-preset",
            preset,
        ]
        try:
            proc = run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return list(links), False

        # 3/4 означают «ни один узел не прошёл», а не сбой запуска.
        if getattr(proc, "returncode", None) not in (0, 3, 4):
            return list(links), False
        if not results_path.exists():
            return list(links), False
        try:
            raw = json.loads(results_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return list(links), False

    passed = parse_results(raw, links)
    if not passed:
        # Чекер отработал, но не нашёл живых узлов. Оставляем снимок как есть:
        # лучше оставить проверенные TLS-узлы, чем сломать все подписки.
        return list(links), True
    return passed, True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="generated/free_snapshot.json")
    parser.add_argument(
        "--binary",
        default=None,
        help="путь к xray-knife (по умолчанию XRAY_KNIFE_BIN или PATH)",
    )
    parser.add_argument("--preset", default=DEFAULT_PRESET)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    args = parser.parse_args(argv)

    data, links = load_links(args.snapshot)
    passed, ok = run_validation(
        links,
        args.binary,
        preset=args.preset,
        timeout_s=args.timeout,
        workers=args.workers,
    )
    report = {"ok": ok, "total": len(links), "passed": len(passed), "preset": args.preset}
    print(json.dumps(report, ensure_ascii=False))
    if ok:
        write_outputs(
            passed,
            args.snapshot.parent,
            updated_at=str(data.get("updated_at") or ""),
            status=data.get("status") if isinstance(data.get("status"), dict) else None,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
