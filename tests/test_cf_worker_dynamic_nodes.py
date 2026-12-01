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
    r = run(["npx", "--yes", "tsx", "tests/cf_worker_dynamic_nodes_check.ts"])
    assert r.returncode == 0, f"tsx check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"


def test_pages_vless_worker_syntax():
    r = run(["node", "--check", "cloudflare-pages-vless/_worker.js"])
    assert r.returncode == 0, f"node --check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
