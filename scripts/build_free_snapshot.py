# -*- coding: utf-8 -*-
"""Готовит компактный снимок проверенных узлов для воркера и бэкапов клиентов.

Запуск в CI: ``python scripts/build_free_snapshot.py``. Скрипт использует только
стандартную библиотеку: читает уже существующие allowlist-источники из
``netrun_worker/free_sources.txt`` и ``aggregator/filter/source_selector.py``,
параллельно скачивает их (не более 16 воркеров), применяет канонический фильтр
``shared.node_filter`` и делает реальный TLS ServerHello-проб вместо TCP-ping.

Тесты могут полностью подменить сеть через аргументы ``build_snapshot``:
``fetcher`` получает источник и возвращает список ссылок, ``prober`` получает
ссылку и возвращает latency в мс (или None при ошибке рукопожатия).
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.node_filter import (  # noqa: E402
    extract_host_port_sni,
    extract_links,
    is_supported_link,
    link_protocol,
    parse_vless,
)

USER_AGENT = "taskovpn-node-builder/1.0"
MAX_WORKERS = 16
MAX_SOURCE_BYTES = 16 * 1024 * 1024
SOURCE_TIMEOUT = 8.0
TLS_TIMEOUT = 3.0
MAX_LATENCY_MS = 1500.0
TOP_LIMIT = 150
PER_SOURCE_LIMIT = max(50, int(os.getenv("FREE_NODES_PER_SOURCE", "200")))
PROBE_LIMIT = max(TOP_LIMIT, int(os.getenv("FREE_NODES_PROBE_LIMIT", "1200")))
SHARD_COUNT = 5
OUTPUT_DIR = ROOT / "generated"

Fetcher = Callable[[dict[str, str]], list[str]]
Prober = Callable[[str], float | None]


def load_sources(root: Path = ROOT) -> list[dict[str, str]]:
    """Собирает sources из уже существующих файлов проекта, без хардкода URL."""
    sources: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(name: str, url: str) -> None:
        try:
            split = urlsplit(url.strip())
        except ValueError:
            return
        if split.scheme not in ("http", "https") or not split.netloc or url in seen:
            return
        seen.add(url)
        sources.append({"name": name.strip() or "source", "url": url.strip()})

    allowlist = root / "netrun_worker" / "free_sources.txt"
    if allowlist.is_file():
        for line in allowlist.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2 and not line.lstrip().startswith("#"):
                add(parts[0], parts[1])

    # Агрегатор хранит URLs literals в SOURCES_MAP; читаем их через ast, чтобы
    # не импортировать агрегатор и не тянуть его зависимости в stdlib-CI.
    selector = root / "aggregator" / "filter" / "source_selector.py"
    if selector.is_file():
        try:
            tree = ast.parse(selector.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, SyntaxError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                url = node.value
                if not url.startswith(("http://", "https://")):
                    continue
                tail = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] or "source"
                add(f"aggregator:{tail}", url)
    return sources


def fetch_source(source: dict[str, str], timeout: float = SOURCE_TIMEOUT) -> list[str]:
    """Скачивает один источник и возвращает кандидатов-ссылки."""
    request = Request(source["url"], headers={"User-Agent": USER_AGENT})
    response = urlopen(request, timeout=timeout)
    try:
        raw = response.read(MAX_SOURCE_BYTES + 1)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    if isinstance(raw, bytes):
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValueError("source too large")
        text = raw.decode("utf-8", "ignore")
    elif isinstance(raw, str):
        text = raw
    else:
        raise TypeError("unexpected response body")
    return extract_links(text)


def _extension(kind: int, body: bytes) -> bytes:
    return kind.to_bytes(2, "big") + len(body).to_bytes(2, "big") + body


def _client_hello(server_name: str | None) -> bytes:
    """Минимальный TLS 1.2 ClientHello с SNI, ALPN и supported_versions."""
    extensions = b""
    if server_name:
        try:
            name = server_name.encode("idna")
        except UnicodeError:
            name = server_name.encode("ascii", "ignore")
        if name:
            entry = b"\x00" + len(name).to_bytes(2, "big") + name
            extensions += _extension(0x0000, entry)
    extensions += _extension(0x000A, b"\x00\x04\x00\x1D\x00\x17")  # x25519, secp256r1
    extensions += _extension(0x000B, b"\x02\x00\x01")  # ec_point_formats
    extensions += _extension(0x002B, b"\x02\x03\x04\x03\x03")  # TLS 1.3, 1.2
    alpn = b"\x02h2\x08http/1.1"
    extensions += _extension(0x0010, len(alpn).to_bytes(2, "big") + alpn)
    ciphers = bytes.fromhex("130113021303c02fc02cc030002f0035")
    body = (
        b"\x03\x03"
        + os.urandom(32)
        + b"\x00"
        + len(ciphers).to_bytes(2, "big")
        + ciphers
        + b"\x01\x00"
        + len(extensions).to_bytes(2, "big")
        + extensions
    )
    handshake = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + len(handshake).to_bytes(2, "big") + handshake


def _recv_exact(sock: Any, size: int) -> bytes:
    chunks: list[bytes] = []
    received = 0
    while received < size:
        chunk = sock.recv(size - received)
        if not chunk:
            raise EOFError("connection closed")
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)


def _tls_context() -> ssl.SSLContext:
    """Контекст для проверки handshake без доверия сертификату узла.

    Публичные Reality-узлы часто представляют сертификат маскировочного
    домена, поэтому проверка цепочки здесь не нужна: нас интересует только
    факт успешного TLS-handshake и его задержка.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        context.set_alpn_protocols(["h2", "http/1.1"])
    except (ValueError, OSError):  # pragma: no cover - платформенная защита
        pass
    return context


_TLS_CONTEXT = _tls_context()


def tls_serverhello_probe(link: str) -> float | None:
    """Реальная TLS-handshake-проба вместо TCP-ping.

    Возвращает latency в мс только при успешном handshake и укладке в
    1500 мс; таймаут соединения/рукопожатия — 3 с. Проверяется именно
    ability узла ответить как TLS/Reality-сервер, а не только открытый порт.
    """
    address = extract_host_port_sni(link)
    if address is None:
        return None
    host, port, sni = address
    started = time.monotonic()
    sock: socket.socket | None = None
    try:
        raw = socket.create_connection((host, port), timeout=TLS_TIMEOUT)
        with _TLS_CONTEXT.wrap_socket(
            raw, server_hostname=(sni or host), do_handshake_on_connect=True
        ) as wrapped:
            sock = wrapped
            wrapped.getpeername()
        latency = (time.monotonic() - started) * 1000.0
    except (OSError, ssl.SSLError, ValueError, EOFError):
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    if latency > MAX_LATENCY_MS:
        return None
    return round(latency, 2)


def _safe_fetch(fetcher: Fetcher, source: dict[str, str]) -> list[str]:
    try:
        return list(fetcher(source) or [])
    except Exception:  # недоступный источник не должен ронять весь снимок
        return []


def _safe_probe(prober: Prober, link: str) -> float | None:
    try:
        return prober(link)
    except Exception:  # ошибка рукопожатия = узел не проходит
        return None


def collect_candidates(
    sources: Iterable[dict[str, str]],
    fetcher: Fetcher,
    *,
    max_workers: int = MAX_WORKERS,
    per_source_limit: int = PER_SOURCE_LIMIT,
    probe_limit: int = PROBE_LIMIT,
) -> list[str]:
    """Скачивает источники параллельно и оставляет уникальные валидные ссылки."""
    ordered = list(sources)
    outcomes: list[list[str]] = [[] for _ in ordered]
    if ordered:
        workers = max(1, min(MAX_WORKERS, max_workers))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_safe_fetch, fetcher, source): index
                       for index, source in enumerate(ordered)}
            for future in as_completed(futures):
                outcomes[futures[future]] = future.result()

    candidates: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    for links in outcomes:
        for link in links[:max(0, per_source_limit)]:
            if len(candidates) >= probe_limit:
                return candidates
            if not is_supported_link(link):
                continue
            address = extract_host_port_sni(link)
            if address is None:
                continue
            protocol = link_protocol(link) or ""
            key = (protocol, address[0], address[1])
            if key in seen:
                continue
            seen.add(key)
            candidates.append(link)
    return candidates


def select_fastest(
    links: Iterable[str],
    prober: Prober,
    *,
    max_workers: int = MAX_WORKERS,
    limit: int = TOP_LIMIT,
) -> list[str]:
    """Пробует TLS-рукопожатие и возвращает самые быстрые ссылки."""
    candidates = list(links)
    if not candidates:
        return []
    workers = max(1, min(MAX_WORKERS, max_workers))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        latencies = list(pool.map(lambda link: _safe_probe(prober, link), candidates))

    scored: list[tuple[float, str]] = []
    for link, latency in zip(candidates, latencies):
        if latency is None:
            continue
        try:
            value = float(latency)
        except (TypeError, ValueError):
            continue
        if 0 <= value <= MAX_LATENCY_MS:
            scored.append((value, link))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [link for _, link in scored[: max(0, limit)]]


def _incy_compatible(link: str) -> bool:
    parsed = parse_vless(link, require_secure=True)
    return bool(
        parsed
        and parsed["security"] == "reality"
        and parsed["network"] == "tcp"
        and parsed["flow"] == "xtls-rprx-vision"
    )


def write_backup_shards(
    links: list[str],
    output_dir: Path,
    *,
    count: int = SHARD_COUNT,
    seed: str | None = None,
) -> list[Path]:
    """Пишет детерминированно перемешанные копии бэкапа для разных устройств."""
    if count <= 0 or not links:
        return []
    base_seed = seed or hashlib.sha256("\n".join(sorted(links)).encode("utf-8")).hexdigest()
    written: list[Path] = []
    for index in range(1, count + 1):
        rng = random.Random(f"{base_seed}:{index}")
        shuffled = list(links)
        rng.shuffle(shuffled)
        path = output_dir / f"nodes_backup_{index}.txt"
        path.write_text("\n".join(shuffled) + "\n", encoding="utf-8")
        written.append(path)
    return written


def write_outputs(
    links: list[str],
    output_dir: Path = OUTPUT_DIR,
    *,
    updated_at: str | None = None,
    shard_count: int = SHARD_COUNT,
    shard_seed: str | None = None,
) -> dict[str, Any]:
    """Пишет компактный JSON, канонический бэкап, шарды и INCY-список."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = updated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    snapshot = {"updated_at": stamp, "count": len(links), "links": links}
    (output_dir / "free_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    plain = "\n".join(links) + ("\n" if links else "")
    (output_dir / "nodes_backup.txt").write_text(plain, encoding="utf-8")
    write_backup_shards(links, output_dir, count=shard_count, seed=shard_seed)
    incy = [link for link in links if _incy_compatible(link)] or list(links)
    (output_dir / "incy_backup.txt").write_text(
        "\n".join(incy) + ("\n" if incy else ""), encoding="utf-8"
    )
    return snapshot


def build_snapshot(
    sources: Iterable[dict[str, str]] | None = None,
    *,
    fetcher: Fetcher | None = None,
    prober: Prober | None = None,
    output_dir: Path | str | None = None,
    max_workers: int = MAX_WORKERS,
    top_limit: int = TOP_LIMIT,
    per_source_limit: int = PER_SOURCE_LIMIT,
    probe_limit: int = PROBE_LIMIT,
    updated_at: str | None = None,
    shard_count: int = SHARD_COUNT,
    shard_seed: str | None = None,
) -> dict[str, Any]:
    """Полный цикл без сетевых зависимостей при передаче fetcher/prober."""
    selected_sources = list(sources) if sources is not None else load_sources()
    fetch = fetcher or fetch_source
    probe = prober or tls_serverhello_probe
    out = Path(output_dir) if output_dir is not None else OUTPUT_DIR

    candidates = collect_candidates(
        selected_sources,
        fetch,
        max_workers=max_workers,
        per_source_limit=per_source_limit,
        probe_limit=probe_limit,
    )
    if not candidates:
        raise RuntimeError("нет ссылок, прошедших фильтр протоколов")
    selected = select_fastest(candidates, probe, max_workers=max_workers, limit=top_limit)
    if not selected:
        raise RuntimeError("ни один узел не прошёл TLS ServerHello-пробу")
    return write_outputs(
        selected,
        out,
        updated_at=updated_at,
        shard_count=shard_count,
        shard_seed=shard_seed,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR))
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--limit", type=int, default=TOP_LIMIT)
    parser.add_argument("--probe-limit", type=int, default=PROBE_LIMIT)
    parser.add_argument("--shards", type=int, default=SHARD_COUNT)
    parser.add_argument("--shard-seed", default=None)
    args = parser.parse_args(argv)

    snapshot = build_snapshot(
        output_dir=Path(args.output_dir),
        max_workers=args.workers,
        top_limit=args.limit,
        probe_limit=args.probe_limit,
        shard_count=args.shards,
        shard_seed=args.shard_seed,
    )
    print(f"снимок обновлён: {snapshot['count']} узлов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
