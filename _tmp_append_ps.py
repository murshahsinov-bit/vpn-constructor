import pathlib

p = pathlib.Path('PROJECT_STATE.txt')
try:
    s = p.read_text(encoding='utf-8', errors='replace')
except Exception:
    s = p.read_text(encoding='utf-8', errors='ignore')
append = """

## 2026-12-11 (INCY backend + deploy)
- cloudflare/worker.ts: buildIncyFeed now returns 5 profiles (Auto, Telegram, Strict RU bypass with fp/firefox+aggressive fragment, 4th Reserve Xray JSON cascade zapret-desync->cdn-bridge->warp with fallbacks, 5th "Прямой доступ (RU)" freedom+fragment+noises). hardenVless adds light baseline fragment/noises hints.
- .github/workflows/update-nodes.yml: generate sub/incy.txt from generated/free_snapshot.json and add to git add.
- tests: cf_worker_stage2_check.ts rewritten (UTF-8, 5 profiles + expired Telegram-only JSON), cf_worker_dynamic_nodes_check.ts adjusted; python scripts/check_text_hygiene.py OK; pytest 81 passed.
- Android (partial): probe URLs switched to cp.cloudflare.com/captive.apple.com (AppConfig/ShieldInternetProbe/ShieldWatchdog/ShieldVpnController); ShieldConfig fallbacks include static sub/incy.txt mirrors; ShieldWatchdog added 3s startup blockcheck log note (preset rotation not yet implemented).
- Deploy: wrangler deploy (taskovpn-edge) and wrangler pages deploy site --project-name taskovpn-sub done. Pushed commits (f71e0d8..f8b20b3).
"""
p.write_text(s + append, encoding='utf-8')
print('done')
