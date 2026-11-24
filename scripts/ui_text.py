#!/usr/bin/env python3
"""Печатает текст и координаты кликабельных узлов из uiautomator-дампа.

    python scripts/ui_text.py ui.xml
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET


def main() -> int:
    path = sys.argv[1]
    root = ET.parse(path).getroot()
    lines: list[str] = []
    for node in root.iter("node"):
        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        label = text or desc
        if not label:
            continue
        bounds = node.get("bounds") or ""
        match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        center = ""
        if match:
            x1, y1, x2, y2 = map(int, match.groups())
            center = f"({(x1 + x2) // 2},{(y1 + y2) // 2})"
        flags = []
        if node.get("clickable") == "true":
            flags.append("click")
        if node.get("class", "").endswith("EditText"):
            flags.append("edit")
        lines.append(f"{label!r} {center} {' '.join(flags)}".strip())
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
