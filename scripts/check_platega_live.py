#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка боевого/тестового Platega: создание счёта на 10 ₽ и опрос статуса.

Скрипт НЕ печатает токены/секреты и не пишет их в логи. Использует только env:
  PLATEGA_MERCHANT_ID, PLATEGA_SECRET, PLATEGA_API_URL (опционально),
  PLATEGA_RETURN_URL/PLATEGA_FAILED_URL (опционально).

Запуск:
  python scripts/check_platega_live.py --method card
  python scripts/check_platega_live.py --method sbp --poll 6 --interval 10

Скрипт создаёт реальный счёт. Запускайте только когда хотите проверить оплату.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_API = "https://api.payplatform.cc"
METHODS = {"card": 11, "sbp": 2}


def _env(name: str, default: str = "") -> str:
    return str(os.getenv(name, default) or "").strip()


def _request(url: str, *, method: str = "GET", headers: dict[str, str], body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"non-JSON response: {raw[:200]}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("unexpected response type")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Platega live check (10 RUB)")
    parser.add_argument("--method", choices=sorted(METHODS), default="card")
    parser.add_argument("--amount", type=int, default=10)
    parser.add_argument("--poll", type=int, default=0, help="number of status polls")
    parser.add_argument("--interval", type=int, default=10, help="seconds between polls")
    args = parser.parse_args()

    merchant_id = _env("PLATEGA_MERCHANT_ID")
    secret = _env("PLATEGA_SECRET")
    api_url = _env("PLATEGA_API_URL", DEFAULT_API).rstrip("/")
    return_url = _env("PLATEGA_RETURN_URL", "https://t.me/taskovpnbot")
    failed_url = _env("PLATEGA_FAILED_URL", return_url)
    if not merchant_id or not secret:
        print("Missing PLATEGA_MERCHANT_ID/PLATEGA_SECRET", file=sys.stderr)
        return 2
    if args.amount < 1 or args.amount > 10000:
        print("amount must be 1..10000", file=sys.stderr)
        return 2

    headers = {
        "X-MerchantId": merchant_id,
        "X-Secret": secret,
        "Content-Type": "application/json",
    }
    order_id = f"platega-live-check-{int(time.time())}"
    payload = {
        "paymentMethod": METHODS[args.method],
        "paymentDetails": {"amount": float(f"{args.amount:.2f}"), "currency": "RUB"},
        "description": f"TASKO VPN — live check {args.amount} RUB",
        "return": return_url,
        "failedUrl": failed_url,
        "payload": order_id,
        "metadata": {
            "user_email": "live-check@telegram.org",
            "userId": "live-check",
            "userName": "platega-live-check",
            "orderId": order_id,
        },
    }

    print(f"Creating Platega {args.method} invoice for {args.amount} RUB...")
    created = _request(f"{api_url}/transaction/process", method="POST", headers=headers, body=payload)
    tx_id = str(created.get("transactionId") or created.get("id") or "")
    redirect = str(created.get("redirect") or created.get("url") or "")
    status = str(created.get("status") or "")
    if not tx_id:
        print("No transactionId in response", file=sys.stderr)
        return 1
    print(f"transactionId: {tx_id}")
    print(f"status: {status}")
    print(f"redirect: {redirect}")

    for i in range(max(0, args.poll)):
        if i:
            time.sleep(max(1, args.interval))
        info = _request(
            f"{api_url}/transaction/{urllib.parse.quote(tx_id, safe='')}",
            headers=headers,
        )
        print(
            json.dumps(
                {
                    "poll": i + 1,
                    "status": info.get("status"),
                    "amount": (info.get("paymentDetails") or {}).get("amount", info.get("amount")),
                    "currency": (info.get("paymentDetails") or {}).get("currency", info.get("currency")),
                },
                ensure_ascii=False,
            )
        )
        if str(info.get("status") or "").upper() in {"CONFIRMED", "CANCELED", "CHARGEBACKED"}:
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
