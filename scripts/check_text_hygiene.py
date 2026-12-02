#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fails on UTF-8 decode errors, U+FFFD, and common mojibake markers in user-facing files."""
from __future__ import annotations
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = [ROOT/"site", ROOT/"docs/legal", ROOT/"billing_bot/legal_texts.py", ROOT/"metadata"]
EXTS = {".html", ".md", ".txt", ".py", ".json", ".js", ".ts", ".xml", ".yml", ".yaml"}
# Mojibake markers often seen when UTF-8 text was decoded as cp1251/latin1.
MOJIBAKE = ["Рџ", "Р°", "Р±", "РІ", "Рµ", "Рѕ", "Рё", "С‚", "\ufffd"]

def iter_files():
    for p in INCLUDE:
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file() and f.suffix.lower() in EXTS:
                    yield f

bad = []
for f in iter_files():
    data = f.read_bytes()
    try:
        text = data.decode("utf-8", errors="strict")
    except Exception as e:
        bad.append(f"{f}: UTF-8 decode error: {e}")
        continue
    for m in MOJIBAKE:
        if m in text:
            bad.append(f"{f}: contains mojibake/marker {m!r}")
            break

if bad:
    print("Text hygiene failed:")
    for b in bad:
        print(" -", b)
    sys.exit(1)
print("Text hygiene OK")
