import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _resolve(cmd: list[str]) -> list[str]:
    exe = cmd[0]
    resolved = shutil.which(exe)
    if not resolved and os.name == "nt" and not exe.lower().endswith((".cmd", ".exe", ".bat")):
        resolved = shutil.which(exe + ".cmd") or shutil.which(exe + ".exe")
    if resolved:
        return [resolved, *cmd[1:]]
    return cmd


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _resolve(cmd),
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )


def test_cf_worker_dynamic_nodes_logic():
    # Node 22+/26 can execute TS directly; avoids broken npx/tsx caches.
    candidates = [
        ["node", "--experimental-strip-types", "tests/cf_worker_dynamic_nodes_check.ts"],
        ["npx", "--yes", "tsx@4.19.2", "tests/cf_worker_dynamic_nodes_check.ts"],
    ]
    last = None
    for cmd in candidates:
        last = run(cmd)
        if last.returncode == 0:
            return
    r = last
    assert r is not None and r.returncode == 0, f"TS check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"


def test_pages_vless_worker_syntax():
    r = run(["node", "--check", "cloudflare-pages-vless/_worker.js"])
    assert r.returncode == 0, f"node --check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
