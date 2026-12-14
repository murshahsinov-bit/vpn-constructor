#!/usr/bin/env python3
"""TASKO filter scan adapter (tasko-filter-knowledge -> Worker/D1).

Usage:
  python scripts/tasko_filter_scan.py --preset-json shared/dpi_presets.json --region RU
  python scripts/tasko_filter_scan.py --blockcheckw-out blockcheckw.txt --region RU

When blockcheckw is available locally, run it separately and pass its output file.
This script normalizes the result into a TASKO preset report and (optionally) posts it
to /api/filter/report with X-Admin-Token.

No secrets are printed. Set TASKO_API_BASE and TASKO_ADMIN_TOKEN in env when posting.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]


def parse_blockcheckw(text: str) -> dict:
    # Minimal heuristic parser: look for known token hints; fallback to default preset.
    t = (text or "").lower()
    packets = "tlshello"
    length = "1-3"
    interval = "1-2"
    if "http" in t and "tlshello" not in t:
        packets = "http"
    for cand in ("1-1", "1-3", "2-5", "5-10"):
        if cand in t:
            length = cand
            break
    return {
        "id": f"{packets}-{length}",
        "label": f"Auto {packets} {length}",
        "fragment": {"enabled": True, "packets": packets, "length": length, "interval": interval},
        "noise": {"enabled": True, "delay": "5-15", "packet": "10-20"},
        "defaultFingerprint": "chrome",
        "source": "blockcheckw",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset-json", default="shared/dpi_presets.json")
    ap.add_argument("--blockcheckw-out", default="")
    ap.add_argument("--region", default="RU")
    ap.add_argument("--post", action="store_true", help="POST to TASKO_API_BASE/api/filter/report")
    args = ap.parse_args()

    if args.blockcheckw_out:
        text = pathlib.Path(args.blockcheckw_out).read_text(encoding="utf-8", errors="ignore")
        preset = parse_blockcheckw(text)
        payload = {"region": args.region, "preset": {"version": 1, "presets": [preset]}}
    else:
        p = (ROOT / args.preset_json) if not os.path.isabs(args.preset_json) else pathlib.Path(args.preset_json)
        data = json.loads(p.read_text(encoding="utf-8"))
        payload = {"region": args.region, "preset": data}

    print(json.dumps({"ok": True, "region": args.region, "presets": len((payload.get("preset") or {}).get("presets") or [])}, ensure_ascii=False))

    if args.post:
        base = os.environ.get("TASKO_API_BASE", "").rstrip("/")
        token = os.environ.get("TASKO_ADMIN_TOKEN", "")
        if not base or not token:
            print("TASKO_API_BASE/TASKO_ADMIN_TOKEN not set; skip post", file=sys.stderr)
            return 2
        req = urllib.request.Request(base + "/api/filter/report", data=json.dumps(payload).encode("utf-8"), headers={"content-type": "application/json", "x-admin-token": token}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            print(r.read().decode("utf-8", errors="ignore"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
