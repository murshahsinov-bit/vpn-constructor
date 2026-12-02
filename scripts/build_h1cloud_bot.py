#!/usr/bin/env python3
"""Build isolated h1cloud bot package (Variant B, long polling only)."""
from __future__ import annotations
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "taskovpn-h1cloud-bot.zip"
INCLUDE = [
    "billing_bot/__init__.py","billing_bot/core.py","billing_bot/handler.py",
    "billing_bot/logging_safety.py","billing_bot/main.py","billing_bot/payments.py",
    "billing_bot/validators.py","billing_bot/worker_client.py","billing_bot/legal_texts.py","billing_bot/.env.example",
    "shared/__init__.py","shared/constants.py","shared/site_auth.py",
    "assets/TaskoVPN.apk",
    "assets/bot/welcome.png","assets/bot/plans.png","assets/bot/android.png",
    "assets/bot/iphone.png","assets/bot/subscription.png","assets/bot/support.png","assets/bot/payment.png",
]
EXTRA = {
"requirements.txt":"# stdlib only; h1cloud Python 3.12\n",
"main.py":"from billing_bot.main import main\n\nif __name__ == '__main__':\n    main()\n",
"bot.py":"from billing_bot.main import main\n\nif __name__ == '__main__':\n    main()\n",
"README_DEPLOY_H1CLOUD.md":"""# TASKO VPN bot for h1cloud (Variant B)

## Scope
- Telegram billing bot only, **long polling** (`WEBHOOK_ENABLED=false`).
- Site/API/subscription/license generation/emergency workers stay on Cloudflare edge / current origin (`WORKER_BASE_URL=https://taskovpn-edge.tabasaranbusinessman.workers.dev`).

## Package contents
`billing_bot/`, `shared/`, `assets/bot/*.png`, `assets/TaskoVPN.apk`, `requirements.txt`, `.env.example`/`billing_bot/.env.example`, `main.py`, `bot.py`.
No Android src, aggregator, reference dirs, secrets.

## h1cloud panel steps (no public HTTPS webhook)
1. Create bot: Python 3.12, tariff 110 (1 CPU/1 GB/2 GB).
2. Upload/extract ZIP to bot root.
3. Set env vars from `billing_bot/.env.example`. Required: `BOT_TOKEN`, `WORKER_BASE_URL=https://taskovpn-edge.tabasaranbusinessman.workers.dev`, `PUBLIC_BASE_URL` same, `WEBHOOK_ENABLED=false`, `LICENSE_SECRET`, `PLATEGA_MERCHANT_ID`, `PLATEGA_SECRET`. Optional backup: `BACKUP_GIST_ID`, `BACKUP_GIST_TOKEN`, `BACKUP_CHAT_ID`, `DATA_DIR`.
4. Entrypoint: `python main.py` (or `python bot.py`).
5. Start bot. Expected log: webhook deleted / long polling mode.

## Platega confirmation (no public webhook on h1cloud)
- Bot creates Platega transaction via `POST /transaction/process`.
- User can press «Проверить оплату»; bot checks `GET /transaction/{id}`.
- Background polling in long-poll loop checks pending Platega invoices with rate-limit protection.
- `CONFIRMED` => issue license + notify; `CANCELED/CHARGEBACKED` => canceled. Idempotency by `UNIQUE(provider, external_id)`.
- Optional extra: worker has `/webhook/platega/*` routes if Cloudflare edge/origin receives callbacks.

## Smoke test before disabling old Netrun bot
- `/start`, plans from edge, trial.
- Platega small payment: create, check, license issued once; repeat check/webhook does not duplicate.
- Stars/CryptoBot unchanged.
- DATA_DIR backup after payment/trial; restore from Gist on empty DATA_DIR.
- Old Netrun 5849 bot remains active until smoke test passes.

## Cutover
- Only after successful smoke test and explicit confirmation: disable old Netrun bot webhook instance. Do not delete Netrun 5849 before safe cutover.
""",
}

def main():
    missing=[f for f in INCLUDE if not (ROOT/f).exists()]
    if missing:
        print("missing", missing); return 1
    with zipfile.ZipFile(OUT,"w",zipfile.ZIP_DEFLATED) as z:
        for f in INCLUDE:
            z.write(ROOT/f, f)
        for name,content in EXTRA.items():
            z.writestr(name,content)
    print(OUT.name, OUT.stat().st_size)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
