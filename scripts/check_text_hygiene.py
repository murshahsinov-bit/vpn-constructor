#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Text hygiene/compliance gate for TASKO VPN repository.

Checks:
- UTF-8 decode errors and mojibake markers in user-facing/text files.
- Legacy domains/hosts that must not remain in source.
- Banned marketing/technical terms that must not appear in user-facing content.

Scope intentionally excludes build artifacts, vendored deps, git metadata and secrets.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent

SCAN_DIRS = [
    ROOT / "site",
    ROOT / "docs",
    ROOT / "cloudflare",
    ROOT / "shared",
    ROOT / "scripts",
    ROOT / "tests",
    ROOT / "ShieldVPN" / "app" / "src",
    ROOT / "ShieldVPN" / "README_SHIELD.md",
    ROOT / "README.md",
    ROOT / ".github",
    ROOT / "cloudflare-emergency-vless",
    ROOT / "cloudflare-pages-vless",
    ROOT / "free-node-docker",
    ROOT / "generated",
]

TEXT_EXTS = {
    ".html", ".md", ".txt", ".py", ".json", ".js", ".ts", ".tsx", ".jsx",
    ".xml", ".yml", ".yaml", ".toml", ".kt", ".kts", ".properties", ".gradle",
    ".sh", ".ps1", ".css", ".svg", ".conf", ".cfg", ".ini", ".env", ".example",
}

SKIP_PARTS = {
    ".git", ".wrangler", "node_modules", "__pycache__", ".pytest_cache",
    "build", ".gradle", ".idea", "vendor", "github", ".secrets", ".playwright-mcp",
}

                                                
SELF_SKIP = {str((ROOT / "scripts" / "check_text_hygiene.py").resolve()).lower()}

MOJIBAKE = ["\u0420\u045f", "\u0420\u00b0", "\u0420\u00b1", "\u0420\u00b2", "\u0420\u00b5", "\u0420\u0455", "\u0420\u0451", "\u0420\u0458", "\u0420\u00b8", "\u0421\u201a", "\u0421\u0453", "\u0421\u20ac", "\ufffd"]
BROKEN_QUESTION_MARK_EXTS = {".ts", ".js", ".html", ".py", ".kt"}

# Double-encoding UTF-8 -> CP1251/Latin1 mojibake markers (common in broken Russian text).
                                                                                     
DOUBLE_MOJIBAKE_RES = [
                                                                                                       
    re.compile(r"[\u00D0\u00D1][\u0080-\u00BF]"),
    re.compile(r"\u00C3[\u0080-\u00BF]"),
    re.compile(r"\u00C2[\u00A0-\u00BF]"),
    # Common broken punctuation/quote artifacts from double-encoding
    re.compile(r"\u00E2\u20AC|\u00C2[\u00AB\u00BB\u00B7]|\u00EF\u00BB\u00BF"),
]

LEGACY_PATTERNS = [
    r"netrun\.io",
    r"vpn-auth\.de1\.netrun\.io",
    r"\bvpn-auth\b",
    r"beget\.tech",
    r"murshab0",
    r"\bh1cloud\b",
    r"\bbothost\b",
    r"\bnorthflank\b",
    r"happ\.su",
]

                                                                         
BANNED_PATTERNS = [
    r"\bобход\w*",
    r"\bблокиров\w*",
    r"\bцензур\w*",
    r"\bDPI\b",
    r"\bТСПУ\b",
    r"\bглушилк\w*",
    r"\bбел(?:ый|ые|ых|ом|ыми)\s+списк\w*",
    r"\bwhitelist\b",
    r"\bзамедлен\w*",
    r"\bYouTube\b",
    r"\bInstagram\b",
    r"\bTikTok\b",
    r"\bTwitter\b",
    r"\bFacebook\b",
    r"\bWhatsApp\b",
    r"\bВКонтакте\b",
    r"\bОдноклассники\b",
    r"\bBrawl\s*Stars\b",
    r"(?<![-_/])\bHapp\b(?![-_.])",
    r"\bMTProto\b",
    r"\bзаблокированн\w*\s+сайт\w*",
    r"\bфильтрац\w*",
    r"\bограничен\w*\s+доступ\w*",
    r"\bдоступ\w*\s+ограничен\w*",
    r"\bзапрещ\w*",
    r"\bРКН\b",
    r"\bcircumvent\w*",
    r"\bcensorship\b",
    r"\bthrottl\w*",
]

# Narrow exceptions required by product spec (profile name/field names). Keep minimal.
ALLOWED_BANNED_SUBSTRINGS = [
    "whitelist",
    "Whitelist",
    "WHITE",
    "White-Lists",
    "wl_",
    "mode=whitelist",
    "Белые списки (Мобильный режим)",
    "Белые списки",
    "белые списки",
    "белых списков",
    "белых мобильных",
    "белом списке",
]

BANNED_INCLUDE_PATH_SUBSTRINGS = [
    str(Path("ShieldVPN/app/src/main/res")).replace("\\", "/"),
    "/site/",
    "/docs/",
    "/cloudflare/worker.ts",
    "/README.md",
    "/metadata/",
]


def should_skip(path: Path) -> bool:
    if str(path.resolve()).lower() in SELF_SKIP:
        return True
    parts = set(path.parts)
    return bool(parts & SKIP_PARTS)


def iter_files():
    seen = set()
    for p in SCAN_DIRS:
        if not p.exists():
            continue
        candidates = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
        for f in candidates:
            if should_skip(f):
                continue
            if f.suffix.lower() not in TEXT_EXTS and f.name not in {".env.example"}:
                continue
            rp = f.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            yield f


def is_banned_checked(path: Path) -> bool:
    norm = str(path.resolve()).replace("\\", "/")
    if path.name == "free_sources.txt":
                                                                               
        return False
    if any(s in norm for s in BANNED_INCLUDE_PATH_SUBSTRINGS):
        return True
    if path.suffix.lower() in {".html", ".md", ".txt"} and "/tests/" not in norm:
        return True
    return False


def banned_content(path: Path, text: str) -> str:
    """Return only user-visible values for Android resource XML files.

    Resource names such as routing_preset_china_whitelist are identifiers and
    must not trigger the banned-word gate; the text inside <string>/<item> does.
    """
    norm = str(path.resolve()).replace("\\", "/").lower()
    if path.suffix.lower() == ".xml" and "/shieldvpn/app/src/main/res/" in norm:
        values = re.findall(
            r"<(?:string|item)\b[^>]*>(.*?)</(?:string|item)>",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        return "\n".join(values)
    return text


def main() -> int:
    bad: list[str] = []
    legacy_res = [re.compile(p, re.IGNORECASE) for p in LEGACY_PATTERNS]
    banned_res = [re.compile(p, re.IGNORECASE) for p in BANNED_PATTERNS]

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

        # Double-encoding mojibake (UTF-8 -> CP1251/Latin1) — check line by line.
        for i, line in enumerate(text.splitlines(), 1):
            if any(rx.search(line) for rx in DOUBLE_MOJIBAKE_RES):
                                                                                  
                if "http" in line.lower() and not re.search(r'[А-Яа-яЁё]{2,}', line):
                    continue
                bad.append(f"{f}:{i}: contains double-encoded mojibake pattern")
                break

        if f.suffix.lower() in BROKEN_QUESTION_MARK_EXTS:
            for i, line in enumerate(text.splitlines(), 1):
                if "???" not in line:
                    continue
                stripped = line.strip()
                                                                                                                   
                if f.suffix.lower() == ".py" and (
                    stripped.startswith(("r'", 'r"', "re.", "pattern", "#"))
                    or "re.compile" in line or "re.search" in line or "\\?\\?\\?" in line
                ):
                    continue
                if f.suffix.lower() in {".ts", ".js"} and ("RegExp" in line or "/???" in line or "\\?\\?\\?" in line):
                    continue
                bad.append(f"{f}:{i}: contains broken '???' sequence")
                break

        for rx in legacy_res:
            m = rx.search(text)
            if m:
                bad.append(f"{f}: legacy reference {m.group(0)!r}")
                break

        if is_banned_checked(f):
            checked = banned_content(f, text)
            for token in ALLOWED_BANNED_SUBSTRINGS:
                if token:
                    checked = re.sub(re.escape(token), " ", checked, flags=re.IGNORECASE)
            for rx in banned_res:
                m = rx.search(checked)
                if m:
                    bad.append(f"{f}: banned term {m.group(0)!r}")
                    break

    if bad:
        print("Text hygiene failed:")
        for b in bad:
            print(" -", b)
        return 1
    print("Text hygiene OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
