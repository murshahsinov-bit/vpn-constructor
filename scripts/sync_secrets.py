#!/usr/bin/env python3
"""Quietly sync secrets from a local env file to Cloudflare Worker.

Reads KEY=VALUE lines from .secrets/current.env (default) and runs:
  npx wrangler secret put <KEY> --config cloudflare/wrangler.toml
passing the value via stdin. Secret values are NEVER printed.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = ROOT / ".secrets" / "current.env"
DEFAULT_CONFIG = ROOT / "cloudflare" / "wrangler.toml"


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        if key:
            data[key] = value
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--env-file", default=str(DEFAULT_ENV), help="Local env file with secrets (default: .secrets/current.env)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="Wrangler config path")
    ap.add_argument("--only", default="", help="Comma-separated KEY names to sync (default: all keys from file)")
    args = ap.parse_args(argv)

    env_path = Path(args.env_file)
    config_path = Path(args.config)
    if not env_path.is_file():
        print(f"[sync-secrets] env file not found: {env_path}", file=sys.stderr)
        return 2
    if not config_path.is_file():
        print(f"[sync-secrets] wrangler config not found: {config_path}", file=sys.stderr)
        return 2

    secrets = parse_env_file(env_path)
    if args.only.strip():
        allow = {x.strip() for x in args.only.split(",") if x.strip()}
        secrets = {k: v for k, v in secrets.items() if k in allow}
    if not secrets:
        print("[sync-secrets] no secrets to sync")
        return 0

    npx = shutil.which("npx.cmd") or shutil.which("npx") or "npx"
    failures: list[str] = []
    for key, value in secrets.items():
        # Never print value. Pass via stdin.
        cmd = [npx, "wrangler", "secret", "put", key, "--config", str(config_path)]
        proc = subprocess.run(
            cmd,
            input=value,
            text=True,
            capture_output=True,
            shell=False,
        )
        if proc.returncode == 0:
            print(f"[sync-secrets] OK {key}")
        else:
            failures.append(key)
            # Do not print stdout/stderr as they may echo sensitive context.
            print(f"[sync-secrets] FAIL {key} (exit={proc.returncode})", file=sys.stderr)

    if failures:
        print(f"[sync-secrets] failed: {len(failures)} key(s)", file=sys.stderr)
        return 1
    print(f"[sync-secrets] synced {len(secrets)} key(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
