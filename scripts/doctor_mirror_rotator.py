#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Doctor mirror rotator.

Checks mirrors listed in shared/active_mirrors.json, switches active mirror to
the first healthy one, and (when GitHub Pages mirrors are unavailable) can
create a fresh public GitHub Pages mirror repo via GitHub API.

Environment:
  GITHUB_TOKEN / GH_TOKEN   - token with repo permissions (optional but required for auto-create)
  GITHUB_REPO_OWNER         - default: murshahsinov-bit
  GITHUB_REPO_NAME          - default: vpn-constructor
  DOCTOR_TIMEOUT_SEC        - per-request timeout (default: 8)
  DOCTOR_CREATE_ON_PAGES_FAIL - "1" to create new GH Pages repo when all GH Pages mirrors are down (default: 1)

No secrets are printed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
MIRRORS_FILE = ROOT / "shared" / "active_mirrors.json"
SITE_MIRRORS_FILE = ROOT / "site" / "active_mirrors.json"
TIMEOUT = float(os.getenv("DOCTOR_TIMEOUT_SEC", "8"))
OWNER = (os.getenv("GITHUB_REPO_OWNER") or "murshahsinov-bit").strip()
REPO = (os.getenv("GITHUB_REPO_NAME") or "vpn-constructor").strip()
CREATE_ON_PAGES_FAIL = (os.getenv("DOCTOR_CREATE_ON_PAGES_FAIL", "1").strip().lower() not in {"0", "false", "no"})


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _log(msg: str) -> None:
    print(f"[doctor] {msg}", flush=True)


def _token() -> str:
    return (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()


def _load() -> dict[str, Any]:
    if not MIRRORS_FILE.exists():
        return {
            "version": 1,
            "updated_at": _now(),
            "active": "https://tasko.alwaysdata.net",
            "mirrors": [],
        }
    return json.loads(MIRRORS_FILE.read_text(encoding="utf-8"))


def _save(data: dict[str, Any]) -> None:
    data["updated_at"] = _now()
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    MIRRORS_FILE.write_text(text, encoding="utf-8")
    SITE_MIRRORS_FILE.write_text(text, encoding="utf-8")


def _http_status(url: str, *, method: str = "GET", timeout: float = TIMEOUT, headers: dict[str, str] | None = None, body: bytes | None = None) -> int:
    req = Request(url, data=body, method=method)
    req.add_header("User-Agent", "taskovpn-doctor/1.0")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=timeout) as resp:
            # Drain a tiny bit to ensure request completed.
            try:
                resp.read(64)
            except Exception:
                pass
            return int(getattr(resp, "status", 200) or 200)
    except HTTPError as e:
        return int(getattr(e, "code", 0) or 0)
    except (URLError, TimeoutError, OSError, ValueError):
        return 0


def check_mirror(m: dict[str, Any]) -> bool:
    if not m.get("enabled", True):
        return False
    health = str(m.get("health") or m.get("url") or "").strip()
    if not health:
        return False
    status = _http_status(health)
    ok = 200 <= status < 400
    _log(f"check {m.get('name','?')} status={status} ok={ok}")
    return ok


def _gh_api(method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    token = _token()
    if not token:
        return 0, {"error": "no_token"}
    url = f"https://api.github.com{path}"
    body = None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
    req = Request(url, data=body, method=method, headers=headers)
    req.add_header("User-Agent", "taskovpn-doctor/1.0")
    try:
        with urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read(65536).decode("utf-8", "ignore")
            try:
                data = json.loads(raw) if raw else {}
            except Exception:
                data = {"raw": raw[:500]}
            return int(getattr(resp, "status", 200) or 200), data if isinstance(data, dict) else {"data": data}
    except HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "ignore")
        except Exception:
            raw = ""
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {"raw": raw[:500]}
        return int(getattr(e, "code", 0) or 0), data if isinstance(data, dict) else {"data": data}
    except Exception as e:
        return 0, {"error": type(e).__name__}


REQUIRED_MIRRORS = [
    {
        "name": "alwaysdata",
        "url": "https://tasko.alwaysdata.net",
        "health": "https://tasko.alwaysdata.net/health",
        "type": "proxy",
        "enabled": True,
    },
    {
        "name": "github-pages-main",
        "url": "https://murshahsinov-bit.github.io/vpn-constructor",
        "health": "https://murshahsinov-bit.github.io/vpn-constructor/shared/active_mirrors.json",
        "type": "github-pages",
        "enabled": True,
    },
    {
        "name": "github-pages-mirror",
        "url": "https://murshahsinov-bit.github.io/taskovpn-mirror",
        "health": "https://murshahsinov-bit.github.io/taskovpn-mirror/index.html",
        "type": "github-pages",
        "enabled": True,
    },
    {
        "name": "jsdelivr",
        "url": "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main",
        "health": "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/shared/active_mirrors.json",
        "type": "cdn",
        "enabled": True,
    },
]


def _ensure_required_mirrors(data: dict[str, Any]) -> dict[str, Any]:
    mirrors = [m for m in (data.get("mirrors") or []) if isinstance(m, dict)]
    by_url = {str(m.get("url") or "").rstrip("/"): m for m in mirrors}
    changed = False
    for req in REQUIRED_MIRRORS:
        url = req["url"].rstrip("/")
        if url in by_url:
            # keep enabled/health fresh
            m = by_url[url]
            for k in ("name", "health", "type"):
                if not m.get(k):
                    m[k] = req[k]
                    changed = True
            if m.get("enabled") is False:
                m["enabled"] = True
                changed = True
        else:
            mirrors.append(dict(req))
            by_url[url] = mirrors[-1]
            changed = True
    if changed:
        data["mirrors"] = mirrors
    return data


def _age_hours(path: Path) -> float | None:
    try:
        mtime = path.stat().st_mtime
    except Exception:
        return None
    return max(0.0, (time.time() - mtime) / 3600.0)


def _snapshot_live_count(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0
    links = data.get("links")
    if isinstance(links, list):
        # count non-empty vless/trojan/ss links
        n = 0
        for x in links:
            s = str(x or "").strip()
            if s.startswith(("vless://", "trojan://", "ss://", "vmess://")):
                n += 1
        if n > 0:
            return n
    count = data.get("count")
    try:
        return max(0, int(count))
    except Exception:
        return 0


def _incy_live_count(path: Path) -> int:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return 0
    n = 0
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("vless://", "trojan://", "ss://", "vmess://", "hy2://", "hysteria2://")):
            n += 1
    return n


def _remote_incy_live_count(url: str) -> int:
    req = Request(url)
    req.add_header("User-Agent", "taskovpn-doctor/1.0")
    try:
        with urlopen(req, timeout=TIMEOUT) as resp:
            text = resp.read(262144).decode("utf-8", "ignore")
    except Exception:
        return 0
    n = 0
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("vless://", "trojan://", "ss://", "vmess://", "hy2://", "hysteria2://")):
            n += 1
    return n


def check_pool_health() -> dict[str, Any]:
    """Check freshness/count of free snapshot and sub/incy.txt.

    Note: sub/incy.txt publication is mirror-managed (taskovpn-mirror). Local file
    in main repo may be absent/stale; in that case we check the mirror copy and do
    not fail pool health only because the local main-repo copy is missing.
    """
    snap = ROOT / "generated" / "free_snapshot.json"
    incy = ROOT / "sub" / "incy.txt"
    snap_count = _snapshot_live_count(snap)
    incy_count = _incy_live_count(incy)
    snap_age_h = _age_hours(snap)
    incy_age_h = _age_hours(incy)
    max_age_h = 12.0
    min_nodes = 3
    reasons: list[str] = []
    warnings: list[str] = []
    if snap_count < min_nodes:
        reasons.append(f"free_snapshot_live={snap_count}<{min_nodes}")
    if snap_age_h is None:
        reasons.append("free_snapshot_missing")
    elif snap_age_h > max_age_h:
        reasons.append(f"free_snapshot_age_h={snap_age_h:.1f}>{max_age_h}")

    # incy.txt: prefer local when fresh/healthy, else fallback to mirror-managed copy.
    mirror_incy_url = "https://murshahsinov-bit.github.io/taskovpn-mirror/sub/incy.txt"
    mirror_configured = any(
        str(m.get("name")) == "github-pages-mirror" and m.get("enabled", True)
        for m in REQUIRED_MIRRORS
    )
    local_incy_ok = (incy_age_h is not None and incy_age_h <= max_age_h and incy_count >= min_nodes)
    incy_source = "local"
    if not local_incy_ok:
        remote_count = _remote_incy_live_count(mirror_incy_url)
        if remote_count >= min_nodes:
            incy_count = remote_count
            incy_age_h = None  # mirror copy freshness not derived from local mtime
            incy_source = "mirror"
        else:
            # Local is missing/stale/low; mirror is configured as publication target.
            if incy_age_h is None:
                msg = "incy_missing_local"
            elif incy_age_h > max_age_h:
                msg = f"incy_age_h_local={incy_age_h:.1f}>{max_age_h}"
            else:
                msg = f"incy_live_local={incy_count}<{min_nodes}"
            if mirror_configured:
                warnings.append(msg + "(mirror-managed)")
                if remote_count > 0:
                    warnings.append(f"incy_mirror_live={remote_count}<{min_nodes}")
                incy_source = "mirror-unhealthy"
            else:
                # no mirror configured: keep old fatal behavior
                if incy_age_h is None:
                    reasons.append("incy_missing")
                else:
                    if incy_count < min_nodes:
                        reasons.append(f"incy_live={incy_count}<{min_nodes}")
                    if incy_age_h > max_age_h:
                        reasons.append(f"incy_age_h={incy_age_h:.1f}>{max_age_h}")
                incy_source = "local"

    ok = len(reasons) == 0
    return {
        "ok": ok,
        "reasons": reasons,
        "warnings": warnings,
        "incy_source": incy_source,
        "snapshot_count": snap_count,
        "incy_count": incy_count,
        "snapshot_age_h": round(snap_age_h, 2) if snap_age_h is not None else None,
        "incy_age_h": round(incy_age_h, 2) if incy_age_h is not None else None,
    }


def trigger_update_nodes_workflow() -> bool:
    """Trigger 'Update free node snapshot' workflow via GitHub API (GITHUB_TOKEN)."""
    token = _token()
    if not token:
        _log("skip workflow trigger: no GITHUB_TOKEN")
        return False
    # workflow_dispatch endpoint
    path = f"/repos/{OWNER}/{REPO}/actions/workflows/update-nodes.yml/dispatches"
    status, data = _gh_api("POST", path, {"ref": os.getenv("GITHUB_REF_NAME") or "main"})
    if status in (201, 204):
        _log("triggered workflow Update free node snapshot (update-nodes.yml)")
        return True
    _log(f"workflow trigger failed status={status}")
    # best-effort: do not leak token/response body details
    return False


def _cf_update_active_mirror(active_url: str) -> bool:
    """Best-effort: update Cloudflare Worker ACTIVE_MIRROR_URL variable if CF API creds exist."""
    token = (os.getenv("CLOUDFLARE_API_TOKEN") or os.getenv("CF_API_TOKEN") or "").strip()
    account_id = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or os.getenv("CF_ACCOUNT_ID") or "").strip()
    worker_name = (os.getenv("CLOUDFLARE_WORKER_NAME") or os.getenv("CF_WORKER_NAME") or "taskovpn-edge").strip()
    if not token or not account_id:
        _log("skip CF worker mirror update: no CF API token/account")
        return False
    # Use Cloudflare API to patch worker settings/vars (best-effort; API shape may vary).
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/scripts/{worker_name}/settings"
    payload = {"variables": {"ACTIVE_MIRROR_URL": active_url}}
    body = json.dumps(payload).encode("utf-8")
    req = Request(url, data=body, method="PATCH", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    try:
        with urlopen(req, timeout=TIMEOUT) as resp:
            _ = resp.read(256)
            ok = 200 <= int(getattr(resp, "status", 200) or 200) < 300
            _log(f"cf worker mirror update status={getattr(resp, 'status', 200)} ok={ok}")
            return ok
    except Exception as e:
        _log(f"cf worker mirror update failed ({type(e).__name__})")
        return False


def _run_git(args: list[str], *, cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(cwd or ROOT), text=True, capture_output=True, check=check)


def _create_pages_repo() -> str | None:
    """Create a fresh public GitHub Pages mirror repo and return its pages URL."""
    token = _token()
    if not token:
        _log("skip create pages repo: no GITHUB_TOKEN")
        return None

    ts = int(time.time())
    name = f"taskovpn-node-{ts}"
    _log(f"creating public repo {OWNER}/{name}")
    status, data = _gh_api("POST", "/user/repos", {
        "name": name,
        "description": "TASKO VPN mirror node (auto-created)",
        "private": False,
        "auto_init": True,
        "has_issues": False,
        "has_projects": False,
        "has_wiki": False,
    })
    if status not in (200, 201):
        # Fallback for org/user endpoint differences
        status2, data2 = _gh_api("POST", f"/orgs/{OWNER}/repos", {
            "name": name,
            "description": "TASKO VPN mirror node (auto-created)",
            "private": False,
            "auto_init": True,
        })
        if status2 not in (200, 201):
            _log(f"repo create failed status={status}/{status2}")
            return None
        data = data2

    default_branch = str(data.get("default_branch") or "main")

    # Enable GitHub Pages (legacy/build_type workflow for main branch root)
    status_pages, _ = _gh_api("POST", f"/repos/{OWNER}/{name}/pages", {
        "source": {"branch": default_branch, "path": "/"},
        "build_type": "legacy",
    })
    if status_pages not in (200, 201, 202, 204, 409):
        # Try newer schema
        _gh_api("POST", f"/repos/{OWNER}/{name}/pages", {
            "build_type": "legacy",
            "source": {"branch": default_branch, "path": "/"},
        })

    # Push minimal mirror content (index.html + active_mirrors.json) using git.
    # We avoid printing token; embed in URL only for local git command env.
    work = ROOT / ".tmp" / f"mirror-{name}"
    work.parent.mkdir(parents=True, exist_ok=True)
    if work.exists():
        # best-effort cleanup
        try:
            import shutil
            shutil.rmtree(work, ignore_errors=True)
        except Exception:
            pass
    clone_url = f"https://x-access-token:{token}@github.com/{OWNER}/{name}.git"
    r = _run_git(["clone", "--depth", "1", clone_url, str(work)])
    if r.returncode != 0:
        _log("git clone failed for new mirror repo")
        return None

    # Minimal static mirror payload: index + shared/site active_mirrors.json
    (work / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'><meta http-equiv='refresh' content='0; url=./site/'>"
        "<title>TASKO VPN Mirror</title></head><body>Mirror</body></html>\n",
        encoding="utf-8",
    )
    (work / "shared").mkdir(parents=True, exist_ok=True)
    (work / "site").mkdir(parents=True, exist_ok=True)
    mirrors_payload = _load()
    # Point active to this mirror itself so clients can discover it.
    mirror_url = f"https://{OWNER}.github.io/{name}"
    mirrors_payload["active"] = mirror_url
    # Ensure this mirror is present in list.
    mirrors = [m for m in mirrors_payload.get("mirrors", []) if isinstance(m, dict)]
    if not any(str(m.get("url", "")).rstrip("/") == mirror_url for m in mirrors):
        mirrors.insert(0, {
            "name": name,
            "url": mirror_url,
            "health": f"{mirror_url}/index.html",
            "type": "github-pages",
            "enabled": True,
            "auto_created": True,
        })
    mirrors_payload["mirrors"] = mirrors
    payload_text = json.dumps(mirrors_payload, ensure_ascii=False, indent=2) + "\n"
    (work / "shared" / "active_mirrors.json").write_text(payload_text, encoding="utf-8")
    (work / "site" / "active_mirrors.json").write_text(payload_text, encoding="utf-8")
    # Copy current static site for mirror browsing (best-effort, small)
    try:
        import shutil
        src_site = ROOT / "site"
        if src_site.exists():
            # copytree into work/site (already exists) - copy contents
            for item in src_site.iterdir():
                dst = work / "site" / item.name
                if item.is_dir():
                    if dst.exists():
                        shutil.rmtree(dst, ignore_errors=True)
                    shutil.copytree(item, dst)
                else:
                    shutil.copy2(item, dst)
    except Exception:
        pass

    _run_git(["add", "-A"], cwd=work)
    _run_git(["config", "user.email", "doctor@users.noreply.github.com"], cwd=work)
    _run_git(["config", "user.name", "TASKO Doctor"], cwd=work)
    c = _run_git(["commit", "-m", "chore: init mirror node"], cwd=work)
    if c.returncode != 0:
        # maybe nothing to commit
        pass
    p = _run_git(["push", "origin", f"HEAD:{default_branch}"], cwd=work)
    if p.returncode != 0:
        _log("git push failed for new mirror repo")
        return None

    # Best-effort: request pages build
    _gh_api("POST", f"/repos/{OWNER}/{name}/pages/builds", None)

    return mirror_url


def main() -> int:
    data = _load()
    data = _ensure_required_mirrors(data)
    mirrors = [m for m in (data.get("mirrors") or []) if isinstance(m, dict)]
    if not mirrors:
        _log("no mirrors configured")
        return 1

    # 1) Pool/subscription health self-check (snapshot + incy freshness/count)
    pool = check_pool_health()
    _log(
        "pool_health ok={ok} snapshot={sc} incy={ic} snap_age_h={sa} incy_age_h={ia} incy_source={src}".format(
            ok=pool["ok"],
            sc=pool["snapshot_count"],
            ic=pool["incy_count"],
            sa=pool["snapshot_age_h"],
            ia=pool["incy_age_h"],
            src=pool.get("incy_source", "local"),
        )
    )
    if pool["reasons"]:
        _log("pool_health_reasons=" + ";".join(pool["reasons"]))
    if pool.get("warnings"):
        _log("pool_health_warnings=" + ";".join(pool["warnings"]))
    data["last_pool_check"] = {"at": _now(), **pool}

    # Auto-trigger Update free node snapshot when pool is degraded.
    if not pool["ok"]:
        triggered = trigger_update_nodes_workflow()
        data["last_snapshot_trigger"] = {"at": _now(), "triggered": triggered, "reasons": pool["reasons"]}

    # 2) Mirror availability checks (all active mirrors)
    statuses: list[tuple[dict[str, Any], bool]] = []
    for m in mirrors:
        statuses.append((m, check_mirror(m)))

    healthy = [m for m, ok in statuses if ok]
    healthy_pages = [m for m, ok in statuses if ok and str(m.get("type")) == "github-pages"]

    current_active = str(data.get("active") or "").strip().rstrip("/")
    current_ok = any(ok and str(m.get("url") or "").rstrip("/") == current_active for m, ok in statuses)

    chosen = None
    if current_ok:
        chosen = current_active
        _log(f"active mirror still healthy: {chosen}")
    elif healthy:
        # Prefer non-CDN proxy first, then github pages, then cdn
        def _rank(m: dict[str, Any]) -> int:
            t = str(m.get("type") or "")
            if t == "proxy":
                return 0
            if t == "github-pages":
                return 1
            return 2
        healthy_sorted = sorted(healthy, key=_rank)
        chosen = str(healthy_sorted[0].get("url") or "").strip().rstrip("/")
        _log(f"switching active mirror to: {chosen}")
    else:
        _log("no healthy mirrors found")

    # If no healthy GH Pages mirrors, create a new one.
    if not healthy_pages and CREATE_ON_PAGES_FAIL:
        new_url = _create_pages_repo()
        if new_url:
            new_url = new_url.rstrip("/")
            # refresh list in data (may have been updated inside creator)
            data = _load()
            data = _ensure_required_mirrors(data)
            mirrors = [m for m in (data.get("mirrors") or []) if isinstance(m, dict)]
            if not any(str(m.get("url") or "").rstrip("/") == new_url for m in mirrors):
                mirrors.insert(0, {
                    "name": new_url.rsplit("/", 1)[-1],
                    "url": new_url,
                    "health": f"{new_url}/index.html",
                    "type": "github-pages",
                    "enabled": True,
                    "auto_created": True,
                })
                data["mirrors"] = mirrors
            if not chosen:
                chosen = new_url
            _log(f"new github pages mirror ready: {new_url}")

    prev_active = str(data.get("active") or "").strip().rstrip("/")
    if chosen:
        data["active"] = chosen
        # On active mirror change/failover, best-effort update Cloudflare Worker mirror var.
        if chosen.rstrip("/") != prev_active:
            _cf_update_active_mirror(chosen)

    # Mark statuses
    status_map = {str(m.get("name") or m.get("url")): ok for m, ok in statuses}
    data["last_check"] = {"at": _now(), "status": status_map}
    _save(data)
    _log(f"active={data.get('active')} healthy={len(healthy)}/{len(mirrors)} pool_ok={pool['ok']}")
    return 0 if (healthy or data.get("active")) else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
