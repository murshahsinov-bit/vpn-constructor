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

## Traffic split / VLESS gateway scaling (ops)

Goal: reduce load on Alwaysdata by splitting roles. Keep Alwaysdata as a VLESS-over-WS gateway only; move `/api/*` and `/sub/*` traffic to the Cloudflare Worker on a custom domain.

### 1) Split roles (API/sub -> Worker custom domain, WS stays on Alwaysdata)

- Bind a custom domain to the Worker (`taskovpn-edge`, see `cloudflare/wrangler.toml`) on a cheap/free domain zone you control (for example a `.pp.ua` or `.eu.org` domain). In Cloudflare Dashboard: Workers & Pages -> `taskovpn-edge` -> Settings -> Domains & Routes -> Add Custom Domain (or route). The domain must be on Cloudflare DNS.
- Verify the Worker serves the endpoints on the custom domain:
  - `https://<your-domain>/healthz`
  - `https://<your-domain>/api/plans`
  - `https://<your-domain>/sub/<token>` (or your sub path)
- Point bot/webapp/sub consumers to the custom domain (env/config that holds the public API/sub base), not to `tasko.alwaysdata.net` for `/api/*` or `/sub/*`.
- Keep Alwaysdata for VLESS WS only: clients connect to `wss://tasko.alwaysdata.net/ws` (gateway). After the split, Alwaysdata does not need to be the public `/api/*`/`/sub/*` entrypoint; the built-in Alwaysdata `/api/*,/sub/*` proxy-to-edge is only a fallback and can remain unused.
- Do not put real secrets in docs or git. Keep domain names/UUIDs in env/secrets where appropriate.

### 2) Add 2-3 extra VLESS gateways to `PRIORITY_VLESS_POOL`

`PRIORITY_VLESS_POOL` is a Worker secret (comma/newline/space-separated `vless://` links). The Worker picks a node deterministically per user (`hash(user_id/sub/token) % pool`) and balances load across healthy gateways.

Current example gateway: `tasko.alwaysdata.net` (Alwaysdata, path `/ws`).

Format (one link per gateway; placeholders only):

```text
vless://<UUID>@tasko.alwaysdata.net:443?encryption=none&security=tls&type=ws&host=tasko.alwaysdata.net&path=%2Fws#tasko-alwaysdata
vless://<UUID>@<gateway-2-host>:443?encryption=none&security=tls&type=ws&host=<gateway-2-host>&path=%2Fws#tasko-gw2
vless://<UUID>@<gateway-3-host>:443?encryption=none&security=tls&type=ws&host=<gateway-3-host>&path=%2Fws#tasko-gw3
```

Notes:
- Use the same `<UUID>` as `VLESS_UUID` configured on each gateway (or a per-gateway UUID if you operate them separately), but never commit real UUIDs.
- To scale VLESS gateways, deploy `alwaysdata/vless-ws.js` on additional Alwaysdata accounts (Node.js site), set env `VLESS_UUID` (required) and optional `WS_PATH=/ws` (or pass `--uuid/--path` args), verify `/health` and WSS on each `<acc>.alwaysdata.net`, then add each `vless://` link to `PRIORITY_VLESS_POOL`.
- Update the pool secret (value is the multiline/comma-separated list; command reads from stdin, no secret echoed):

```bash
npx wrangler secret put PRIORITY_VLESS_POOL --config cloudflare/wrangler.toml
# paste the vless:// links, then press Enter and Ctrl+D (Ctrl+Z+Enter on Windows)
```

- Health checks: set `PRIORITY_POOL_HEALTH_URLS` (secret, comma/newline separated `https://<host>/health` URLs) so `uptime-monitor.yml` pings every gateway; the workflow also derives `/health` from `PRIORITY_VLESS_POOL` hostnames.

### 3) Snapex webhook secret (no API-confirmation dependency)

Set `SNAPEX_WEBHOOK_SECRET` so Snapex webhooks are verified by signature and do not depend on API status confirmation (unsigned webhook path logs a warning and requires API confirmation).

```bash
npx wrangler secret put SNAPEX_WEBHOOK_SECRET --config cloudflare/wrangler.toml
# paste placeholder/example: <snapex-webhook-secret>
```

Use the real secret value from the Snapex dashboard only in the secret prompt / platform secret UI; never commit it, never put it in `.env` files, and never paste it into logs or docs.

## Custom domain cutover (taskonet.dpdns.org) - 2026-12-21

- Custom domain bound to Worker `taskovpn-edge` (Production): `https://taskonet.dpdns.org`
- Primary public API/subscription base is now `https://taskonet.dpdns.org` (defaults in `cloudflare/wrangler.toml`: `PUBLIC_BASE_URL`, `SUBSCRIPTION_BASE_URL`). Cloudflare dashboard vars should match.
- Frontend defaults updated to prefer `taskonet.dpdns.org` with fallbacks:
  - `site/app.js`: custom API domain default + fallback chain includes `taskonet.dpdns.org`, `tasko.alwaysdata.net`, workers.dev, origin.
  - `site/webapp/app.js`: same priority (taskonet first, then Alwaysdata proxy, then workers.dev, then static mirrors).
  - `site/admin/admin.js`: default API base is `taskonet.dpdns.org` (can be overridden in UI/localStorage).
- Alwaysdata role after cutover: VLESS WS gateway only (`wss://tasko.alwaysdata.net/ws`). `alwaysdata/vless-ws.js` `/api/*,/sub/*,/connect/*` proxy target default switched to `https://taskonet.dpdns.org` (RF fallback path, not primary). Keep Node process lightweight.
- CI: deploy workflow smoke-tests workers.dev (hard fail) + `taskonet.dpdns.org` `/healthz` and `/api/public/config` (warning-only while DNS/SSL propagates).
- Deploy after code changes: `cd cloudflare && npx wrangler deploy --config wrangler.toml` (or push to main for gated workflow). No secrets in repo.
