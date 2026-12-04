import os, shutil, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def _resolve(cmd):
    exe = cmd[0]
    resolved = shutil.which(exe)
    if not resolved and os.name == "nt" and not exe.lower().endswith((".cmd",".exe",".bat")):
        resolved = shutil.which(exe + ".cmd") or shutil.which(exe + ".exe")
    if resolved:
        return [resolved, *cmd[1:]]
    return cmd

def run(cmd):
    return subprocess.run(_resolve(cmd), cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False)

def test_cf_worker_stage2_logic():
    r = run(["npx", "--yes", "tsx", "tests/cf_worker_stage2_check.ts"])
    assert r.returncode == 0, f"tsx check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"

def test_emergency_vless_worker_syntax():
    r = run(["node", "--check", "cloudflare-emergency-vless/worker.js"])
    assert r.returncode == 0, f"node --check failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
