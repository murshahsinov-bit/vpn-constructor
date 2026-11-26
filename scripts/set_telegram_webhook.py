#!/usr/bin/env python3
"""Ставит Telegram webhook на воркер Netrun без вывода секретов в логи.

Токен берётся из `.secrets/bot.env`, секрет webhook-а выводится из него точно
так же, как в `netrun_worker/telegram_bot.py`. В консоль попадает только
описание ответа Telegram (сам токен в нём не содержится).

    python scripts/set_telegram_webhook.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET_FILE = ROOT / ".secrets" / "bot.env"
WEBHOOK_URL = "https://vpn-auth.de1.netrun.io/telegram/webhook"


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> int:
    env = load_env(SECRET_FILE)
    token = env.get("BOT_TOKEN", "").strip()
    if not token:
        print("BOT_TOKEN не найден в .secrets/bot.env")
        return 1
    secret = hashlib.sha256(f"shieldvpn-tg-webhook|{token}".encode("utf-8")).hexdigest()[:32]
    setup_key = hashlib.sha256(f"shieldvpn-setup|{token}".encode("utf-8")).hexdigest()[:20]

    payload = json.dumps(
        {
            "url": WEBHOOK_URL,
            "secret_token": secret,
            "allowed_updates": ["message", "callback_query", "pre_checkout_query"],
            "drop_pending_updates": True,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/setWebhook",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        # В исключении может быть URL с токеном — печатаем только тип ошибки.
        print(f"setWebhook: local network error ({type(exc).__name__}), using worker")
        setup_url = f"https://vpn-auth.de1.netrun.io/telegram/setup/{setup_key}"
        setup_request = urllib.request.Request(setup_url, data=b"{}", method="POST")
        try:
            with urllib.request.urlopen(setup_request, timeout=60) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception as setup_exc:
            detail = ""
            if hasattr(setup_exc, "read"):
                try:
                    detail = str(json.loads(setup_exc.read().decode("utf-8")).get("error") or "")
                except Exception:
                    detail = ""
            print(f"setWebhook via worker failed ({type(setup_exc).__name__}) {detail}")
            return 1
        if not body.get("ok"):
            print(f"setWebhook via worker: error {body.get('error', '?')}")
            return 1
        print(f"setWebhook: ok ({body.get('description', '')[:120]})")
        return 0
    if not body.get("ok"):
        print(f"setWebhook: ошибка {body.get('error_code', '?')}")
        return 1
    print(f"setWebhook: ok ({body.get('description', '')[:120]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
