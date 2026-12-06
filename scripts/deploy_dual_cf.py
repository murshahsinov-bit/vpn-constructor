#!/usr/bin/env python3
"""Deploy TASKO VPN worker to primary/secondary Cloudflare accounts.

Reads credentials from environment variables (never hardcode secrets):
  CLOUDFLARE_ACCOUNT_ID_1 / CLOUDFLARE_API_TOKEN_1  (secondary/emergency)
  CLOUDFLARE_ACCOUNT_ID_2 / CLOUDFLARE_API_TOKEN_2  (primary: D1 + bot + pages)

Usage:
  python scripts/deploy_dual_cf.py --target primary
  python scripts/deploy_dual_cf.py --target secondary
  python scripts/deploy_dual_cf.py --target both
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TARGETS = {
    # Primary = account with production D1 + bot + pages
    "primary": {
        "account_env": "CLOUDFLARE_ACCOUNT_ID_2",
        "token_env": "CLOUDFLARE_API_TOKEN_2",
        "label": "Account2 primary (D1+bot+pages)",
    },
    # Secondary = emergency/fallback worker account
    "secondary": {
        "account_env": "CLOUDFLARE_ACCOUNT_ID_1",
        "token_env": "CLOUDFLARE_API_TOKEN_1",
        "label": "Account1 secondary (emergency/fallback)",
    },
}


def run(cmd: list[str], env: dict[str, str]) -> int:
    print("+", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    return proc.returncode


def deploy_one(target: str) -> int:
    spec = TARGETS[target]
    account_id = os.environ.get(spec["account_env"], "").strip()
    token = os.environ.get(spec["token_env"], "").strip()
    if not account_id or not token:
        print(f"[skip] {spec['label']}: missing {spec['account_env']} / {spec['token_env']}")
        return 2

    env = os.environ.copy()
    env["CLOUDFLARE_ACCOUNT_ID"] = account_id
    env["CLOUDFLARE_API_TOKEN"] = token

    print(f"\n==> Deploying worker to {spec['label']}")
    code = run(["npx", "wrangler", "deploy", "--config", "cloudflare/wrangler.toml"], env)
    if code != 0:
        return code

    # Deploy pages only for primary (owns taskovpn-sub project).
    if target == "primary":
        print(f"\n==> Deploying Pages to {spec['label']}")
        code = run(["npx", "wrangler", "pages", "deploy", "site", "--project-name", "taskovpn-sub", "--branch", "main"], env)
        if code != 0:
            return code
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["primary", "secondary", "both"], default="primary")
    args = ap.parse_args()

    targets = ["primary", "secondary"] if args.target == "both" else [args.target]
    failed = 0
    for t in targets:
        rc = deploy_one(t)
        if rc != 0:
            failed = rc
            print(f"[error] target={t} exit={rc}")
            if args.target == "both":
                # continue to attempt secondary/remaining, but return failure
                continue
            return rc
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
