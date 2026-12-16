#!/usr/bin/env python3
"""Apply TASKO VPN bot branding via Telegram Bot API.

Reads BOT_TOKEN from env or .secrets/bot.env. Never prints the token.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ABOUT = "VPN, который просто работает. 3 дня бесплатно, Auto и Smart-DNS для ИИ в РФ."
DESCRIPTION = (
    "TASKO VPN — быстрый VPN без лишних настроек.\n"
    "\n"
    "• 3 дня бесплатно — протестируй перед оплатой\n"
    "• Auto сам подбирает лучший режим под твою сеть\n"
    "• Smart-DNS: ChatGPT, Gemini и другие ИИ работают в РФ без смены российского IP\n"
    "• Одна ссылка подключает iOS, Android и ПК\n"
    "• Оплата в пару тапов, ключ приходит сразу\n"
    "\n"
    "Нажми Start — и подключение займёт минуту."
)
COMMANDS = [
    {"command": "start", "description": "Запустить бота"},
    {"command": "sub", "description": "Моя подписка"},
    {"command": "tariffs", "description": "Тарифы и оплата"},
    {"command": "trial", "description": "3 дня бесплатно"},
    {"command": "ref", "description": "Рефералы и бонусы"},
    {"command": "help", "description": "Помощь и поддержка"},
    {"command": "site", "description": "Сайт и скачать"},
]


def load_token() -> str:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if token:
        return token
    env_path = ROOT / ".secrets" / "bot.env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in ("BOT_TOKEN", "TELEGRAM_BOT_TOKEN"):
                v = v.strip().strip('"').strip("'")
                if v:
                    return v
    raise SystemExit("BOT_TOKEN not found (env or .secrets/bot.env)")


def call_api(token: str, method: str, payload: dict, proxy: str = "", transport: str = "auto") -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _via_urllib() -> dict:
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        opener = urllib.request.build_opener()
        if proxy:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        with opener.open(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def _via_requests() -> dict:
        import requests  # type: ignore

        proxies = {"http": proxy, "https": proxy} if proxy else None
        r = requests.post(url, data=data, headers={"Content-Type": "application/json"}, proxies=proxies, timeout=30)
        return r.json()

    def _via_curl() -> dict:
        # Pass URL via stdin config to avoid exposing token in process args.
        cfg = f"url = \"{url}\"\n"
        cmd = ["curl.exe", "-sS", "--config", "-", "-X", "POST", "-H", "Content-Type: application/json", "--data-binary", "@-"]
        if proxy:
            # socks5h for SOCKS proxies; plain http proxy also works with -x for http proxies.
            if proxy.startswith("socks"):
                cmd[1:1] = ["--proxy", proxy]
            else:
                cmd[1:1] = ["--proxy", proxy]
        p = subprocess.run(cmd, input=(cfg + "data = @-\n").encode("utf-8"), capture_output=True, timeout=40)
        # We sent config on stdin but also need body; easier: use two-step approach.
        # Fallback: run with explicit args but token stays local (not printed). Process args are a risk on multi-user systems,
        # but this is a single-user local machine and we do not print the command.
        raise RuntimeError("curl_config_mode_not_used")

    def _via_curl_simple() -> dict:
        cmd = ["curl.exe", "-sS", "-X", "POST", url, "-H", "Content-Type: application/json", "--data-binary", "@-"]
        if proxy:
            cmd[1:1] = ["--proxy", proxy]
        p = subprocess.run(cmd, input=data, capture_output=True, timeout=40)
        if p.returncode != 0:
            err = (p.stderr or b"").decode("utf-8", errors="ignore")[:200]
            return {"ok": False, "error": "curl_error", "detail": err}
        body = (p.stdout or b"").decode("utf-8", errors="ignore")
        return json.loads(body)

    errors = []
    attempts = []
    if transport == "curl":
        attempts = [_via_curl_simple]
    elif transport == "requests":
        attempts = [_via_requests]
    elif transport == "urllib":
        attempts = [_via_urllib]
    else:
        attempts = [_via_curl_simple, _via_requests, _via_urllib]

    for fn in attempts:
        try:
            return fn()
        except Exception as e:
            errors.append(type(e).__name__)
            continue
    return {"ok": False, "error": "all_transports_failed", "detail": ",".join(errors)[:200]}


def safe_result(res: dict) -> dict:
    # Redact any accidental echo; keep only safe fields.
    out = {"ok": bool(res.get("ok"))}
    if "description" in res:
        out["description"] = res["description"]
    if "error" in res:
        out["error"] = res["error"]
    if "result" in res:
        out["result"] = res["result"] if isinstance(res["result"], bool) else "ok"
    return out


def main() -> int:
    token = load_token()
    results = {}
    results["setMyShortDescription"] = safe_result(call_api(token, "setMyShortDescription", {"short_description": ABOUT}))
    results["setMyDescription"] = safe_result(call_api(token, "setMyDescription", {"description": DESCRIPTION}))
    results["setMyCommands"] = safe_result(call_api(token, "setMyCommands", {"commands": COMMANDS}))
    # Verify getMe (no token printed)
    me = call_api(token, "getMe", {})
    me_safe = {"ok": bool(me.get("ok"))}
    if me.get("ok") and isinstance(me.get("result"), dict):
        r = me["result"]
        me_safe["username"] = r.get("username")
        me_safe["name"] = r.get("first_name")
    else:
        me_safe["description"] = me.get("description")
    results["getMe"] = me_safe

    print(json.dumps(results, ensure_ascii=False, indent=2))
    ok = all(v.get("ok") for v in results.values())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
