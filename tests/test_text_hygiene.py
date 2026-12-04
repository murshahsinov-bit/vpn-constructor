from pathlib import Path
import subprocess, sys

ROOT = Path(__file__).resolve().parent.parent


def test_text_hygiene_script_passes():
    r = subprocess.run([sys.executable, "scripts/check_text_hygiene.py"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, f"text hygiene failed\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
