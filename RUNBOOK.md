# RUNBOOK

## Free node snapshot (expanded selection)

- Cloud collector: `.github/workflows/update-nodes.yml` runs hourly and on manual dispatch.
- Go collector: `scripts/free_nodes_go/main.go` (defaults: `--limit 60 --probe-limit 3000`).
- Python fallback: `scripts/build_free_snapshot.py --limit 60 --probe-limit 3000`.
- Workflow validation: `scripts/xray_http_validate.py` (xray-knife, real HTTP check) runs after build.
- Goal: check a larger VLESS+REALITY and Hysteria2 candidate pool so `generated/free_snapshot.json` keeps 15-25 live nodes when sources allow it.
- Local live test: `python scripts/test_ghoststream_live.py` (parses VLESS/Trojan/Hysteria2; uses local Xray and xray-knife fallback for Hysteria2 when available).

## Daily auto-doctor (free)

- Workflow: `.github/workflows/auto-doctor.yml` (`cron: 0 4 * * *`, UTC) + manual dispatch.
- Script: `node scripts/auto_doctor.mjs`.
- SDK: uses `@opencode/sdk` (`OpenCode.create()` / `opencode.close()`) with a free OpenCode model (`OPENCODE_DOCTOR_MODEL`, default `opencode/gpt-5-nano`).
- What it does:
  1. Checks health of public endpoints (`/healthz`, `/api/plans`, Pages sub endpoint).
  2. Removes dead/empty sources from `shared/free_sources.txt`.
  3. Adds fresh public VLESS+REALITY/Hysteria2 source candidates when alive.
  4. Runs required checks: `python scripts/check_text_hygiene.py`, `pytest tests -q`, `npx wrangler deploy --dry-run --config cloudflare/wrangler.toml`.
- Commit policy: commits only safe changes (`shared/free_sources.txt`, `RUNBOOK.md`) after checks pass; on failure resets working tree.

## Manual checks

```bash
python scripts/check_text_hygiene.py
pytest tests -q
npx wrangler deploy --dry-run --config cloudflare/wrangler.toml
python scripts/test_ghoststream_live.py
```

## Local hooks / secret hygiene

One-time pre-commit hook install (blocks mojibake / hygiene failures before commit):

```bash
cp scripts/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
# Windows PowerShell:
# Copy-Item scripts/pre-commit .git/hooks/pre-commit -Force
```

Enable GitHub Push Protection (free, public repo): GitHub repo Settings -> Code security and analysis -> enable "Secret scanning" and "Push protection".

Quiet secret sync to Cloudflare Worker (reads local `.secrets/current.env`, never prints values):

```bash
python scripts/sync_secrets.py --config cloudflare/wrangler.toml --env-file .secrets/current.env
```
