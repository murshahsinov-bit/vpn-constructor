# TASKO VPN — Custom Protocol / Profile (Stage 1)

> Status: design/spec only (no deploy, no code changes in this stage).
> Sources of truth: donor code in `protocol-donors/` (Xray-core, sing-box, amneziawg-go, hysteria, shadow-tls, gohop, phantun, gost, Xray-OneClick, xray-reality-setup), current TASKO code (`ShieldVPN/` Android, `cloudflare/worker.ts` + `cloudflare/src/*`, `aggregator/run.py`), and project constraints from `AGENTS.md` / `PROJECT_STATE.txt`.
> Date: 2026-12-06. Facts about donor behavior are based on the checked-in donor snapshots; "2026 practice" notes are recommendations derived from those implementations.

## 1. Goal

Define a TASKO-branded profile/protocol envelope that:
- is easy to share/import in TASKO VPN;
- maps to real, working transports (no fantasy transport);
- works on **100% free infra** (Cloudflare Workers/D1/Pages + GitHub + public nodes, no own VPS);
- degrades safely on bad mobile networks (LTE/5G, captive/filtered Wi-Fi);
- keeps **INCY compatibility** for links that are meant to be imported into INCY.

## 2. Chosen name and URI scheme

### Brand/profile name
- **Product name:** `TASKO GhostStream` (profile family name shown in UI/docs).
- **Technical profile id:** `ghoststream` (lowercase, stable).
- **Versioned envelope:** `ghoststream/1` (for future-proofing).

Why this name: "TASKO" keeps brand continuity (`taskovpn://` already exists for activation); "GhostStream" communicates "masked stream" without implying a new wire protocol.

### URI schemes (two layers)

| Scheme | Purpose | Status | Handler |
|---|---|---|---|
| `taskovpn://activate?token=SVS1...` | License activation / deep link from bot/web. | **Already implemented** (ShieldActivity / worker). | TASKO Android only. |
| `taskovpn://import?url=<https-sub-url>` | Import subscription URL (branded wrapper). | **Proposed** (new). | TASKO Android; can also be opened as plain https. |
| `taskovpn://import?data=<base64url-json>` | Import one GhostStream profile bundle (offline/share). | **Proposed** (new). | TASKO Android only. |
| `tasko://...` | Short alias for `taskovpn://...` (same routes). | **Proposed alias** (optional). | TASKO Android only. |
| `vless://...` | Real transport link (Reality/Vision/XHTTP). | **Implemented/standard**. | TASKO Android, INCY, v2rayNG-family. |
| `hysteria2://` / `hy2://` | Real Hysteria2 link (optional). | Standard (only if/when supported). | Clients that support Hy2; **not** current TASKO core path. |
| `ss://` | Fallback legacy links from public pool. | Standard. | Many clients; TASKO can import. |

**Rule:** `taskovpn://` / `tasko://` are *wrappers/profile envelopes*, never a new wire protocol. The actual connection always uses standard `vless://` (or `hy2://` when explicitly enabled).

### GhostStream profile bundle (for `data=`)

Base64URL-encoded UTF-8 JSON (no secrets except the transport link itself; license token must NOT be embedded):

```json
{
  "v": 1,
  "type": "ghoststream",
  "name": "TASKO GhostStream",
  "transport": "vless",
  "link": "vless://<uuid>@<host>:443?...#TASKO",
  "mask": {
    "profile": "adaptive-mobile",
    "fragment": {"packets":"tlshello","length":"80-160","delay":"10-30","maxSplit":"4-8"},
    "noise": {"udp":[{"rand":"10-20","delay":"10-16"}]},
    "utls": {"fingerprint":"chrome","rotate":"session"},
    "alpn": ["h2","http/1.1"]
  }
}
```

Fields are optional; unknown fields ignored. TASKO Android may apply `mask` hints to its local outbound/settings; INCY must never receive this envelope (INCY gets only the inner `vless://`).

## 3. What maps to real transports

### 3.1 Primary (free-infra compatible, current TASKO path)

**VLESS + REALITY + XHTTP** (Android / auto / GhostStream default)
- Real protocol: Xray VLESS.
- Transport: `xhttp` (splithttp/XHTTP in Xray-core).
- TLS: `reality` (XTLS REALITY).
- uTLS fingerprint: `chrome` (default) with rotation policy (see §4).
- Reality params: `pbk` (publicKey), `sid` (shortId), `sni`, `spx` (spiderX) from node/link.
- Flow: empty for XHTTP (Vision flow is TCP-only; see Xray-OneClick notes).

**VLESS + REALITY + TCP + Vision** (iOS/INCY compatibility profile)
- Real protocol: Xray VLESS.
- Transport: `tcp`.
- TLS: `reality`.
- Flow: `xtls-rprx-vision` (default for INCY/TCP profile per worker/docs).
- Used by `/sub/incy.txt` and existing INCY import flow.

This is exactly what TASKO already uses (PROJECT_STATE: "VLESS + XHTTP + Reality" for Android, "TCP + Reality + Vision" for iOS).

### 3.2 Optional profiles (only when a real endpoint exists)

| Profile | Real transport | Free-infra? | Notes |
|---|---|---|---|
| `ghoststream-hy2` | Hysteria2 (QUIC) + salamander obfs | **Only with a Hy2 server**. Not free on CF Workers/Pages/D1. | Good on lossy mobile; bad where UDP/QUIC blocked. Requires server we control or trusted public node. |
| `ghoststream-warp` | WireGuard/WARP | **Partially** (Cloudflare WARP endpoints are free to use, but needs WG client integration and key/bootstrap). | Not current TASKO transport; would need AmneziaWG/WireGuard core path. |
| `ghoststream-awg` | AmneziaWG 2.0 (WG obfuscation) | **Needs WG-capable endpoint/VPS**. | Useful only when we control server; not compatible with public VLESS nodes. |

**Free-infra reality check (important):**
- CF Workers/D1/Pages/GitHub can host: subscription API, license/auth, webapp, node lists, health checks, config generation. **Yes, free.**
- CF Workers cannot terminate arbitrary VLESS/REALITY/XHTTP/Hysteria2/WireGuard data plane. **No.**
- Therefore "works on 100% free infra" means: control plane + distribution on free infra, data plane uses *public/free nodes* (aggregator pool) or user-provided nodes; no TASKO-owned VPS required. This matches current architecture.

### 3.3 Donor mapping (what we reuse conceptually)

- **Xray-core** (`transport/internet/finalmask/*`, `reality`, `splithttp/xhttp`, `tls/utls`): source of FinalMask fragment/noise/header/sudoku/salamander/xdns/xicmp, REALITY, uTLS fingerprints, XHTTP. **Primary donor.**
- **sing-box**: reference for uTLS/REALITY/Hysteria2 integration patterns and modern client structure.
- **amneziawg-go**: AWG 1.5/2.0 params (`Jc/Jmin/Jmax`, `S1-S4`, `H1-H4`, `I1-I5` junk/signature packets, protocol masquerade types 1-5); relevant only for future AWG profile.
- **hysteria (`extras/v2/obfs`)**: Salamander obfs for Hysteria2 (password-based QUIC obfuscation); optional profile.
- **shadow-tls**: TLS-handshake camouflage idea (server relays handshake to real cover site). Not directly embeddable into Xray VLESS flow; conceptual reference only.
- **gohop / phantun / gost**: transport obfuscation references (port/protocol hopping; UDP-over-TCP obfuscation; generic tunnel/proxy). Not used in current TASKO wire path.
- **Xray-OneClick / xray-reality-setup**: operational presets and safe defaults for REALITY/XHTTP/FinalMask.

## 4. Adaptive masking profile (bad mobile nets vs Wi-Fi)

Design principle: **start conservative, escalate only on failure, never break standard INCY links**. Masking is applied by TASKO Android client (Xray-core FinalMask / TLS settings), not by changing the server.

### 4.1 Network classes

| Class | Detection (Android) | Goal |
|---|---|---|
| `wifi-stable` | Wi-Fi + validated + low loss/RTT stable | Max throughput, minimal overhead. |
| `mobile-good` | LTE/5G or Wi-Fi with moderate jitter | Light masking, stable. |
| `mobile-bad` | LTE/5G with high loss/jitter, reconnects, handshake timeouts, or captive/filtered net | Stronger handshake masking, smaller fragments, jitter, retry. |

Signals available without new permissions: `ConnectivityManager` transport type, validated captive portal state, VPN handshake/connect errors, RTT/throughput probe, repeated watchdog failovers (ShieldNodeReporter already exists).

### 4.2 Parameter profiles (TASKO Android / Xray FinalMask)

Xray FinalMask fragment (from `transport/internet/finalmask/fragment/conn.go`): splits TLS ClientHello record (`packets=tlshello`) or first N packets (`packets=1-3` / ranges), with `length` (min-max bytes), `delay` (ms), `maxSplit`. `delay=0` single entry means merge/fast path; non-zero introduces inter-segment sleep.

#### Recommended profiles

| Param | `wifi-stable` | `mobile-good` (default) | `mobile-bad` |
|---|---|---|---|
| Fragment enabled | on (light) | on | on |
| `packets` (REALITY) | `1-3` | `1-3` | `tlshello` (or `1-3` if tlshello fails) |
| `packets` (TLS/non-REALITY) | `tlshello` | `tlshello` | `tlshello` |
| `length` | `50-120` | `80-160` | `40-100` |
| `delay` ms | `0-5` | `10-30` | `20-60` (cap; avoid huge latency) |
| `maxSplit` | `2-4` | `4-8` | `6-12` (but keep <= record size) |
| UDP noise (FinalMask `udp`) | optional light | on | on (light) |
| uTLS fingerprint | `chrome` | `chrome` | rotate `chrome` -> `edge`/`firefox`/`randomized` (supported only) |
| ALPN | from link / `h2,http/1.1` | same | same (do not invent) |
| spiderX | from link | from link | from link (never random-generate) |
| XHTTP mode | from link (`auto`/`packet-up`/`stream-up`) | from link | prefer server-provided; do not force |

**Safe defaults (must not break):** keep fragment bounded (maxSplit small, delay <= 60ms), never fragment non-TLS blindly except as configured, never alter Reality `pbk/sid/sni/spx/server/port/uuid`.

#### Mapping to current TASKO Android knobs (already present)

`CoreOutboundBuilder.updateOutboundFragment()` (current, observed):
- enabled by default (`PREF_FRAGMENT_ENABLED`, default true) for TLS/REALITY.
- REALITY + `tlshello` auto-switches to packets `1-3`.
- defaults: `length=10-20`, `delay(interval)=10-20`, `maxSplit=10`.
- adds UDP noise mask (`rand=10-20`, `delay=10-16`).

This is already a light profile but with very small length (10-20 bytes) and fixed maxSplit=10; Xray-OneClick presets use larger lengths (80-240) and smaller maxSplit ranges. For adaptive mode:
- keep current values as **fallback-safe baseline**;
- expose/adapt presets: `conservative (120-240/5-10/2-4)`, `balanced (100-200/10-20/3-6)`, `aggressive (80-160/10-30/4-8)` (from Xray-OneClick) plus TASKO `mobile-bad` (40-100/20-60/6-12);
- on bad mobile net: increase delay slightly and/or switch packets mode, but **do not** exceed maxSplit 12 / delay 60ms by default.

### 4.3 uTLS fingerprint + spiderX

From Xray-core (`infra/conf/transport_internet.go`, `common/utils/*`): REALITY/TLS supports uTLS fingerprints (chrome/firefox/safari/ios/android/edge/random/randomized/etc., build-dependent). `spiderX` is a REALITY parameter (path-like) used by REALITY; it must come from trusted link/server config.

Policy:
- **Default:** `chrome` (matches most REALITY deployments; xray-reality-setup recommends chrome).
- **Rotation (adaptive, per session/reconnect, not per packet):** `chrome` -> `edge` -> `firefox` -> `randomized` (only if client build supports). Rotate only after repeated handshake/TLS failures.
- **Never rotate** mid-connection; never randomize `spiderX`; never set unsupported fingerprint (Xray rejects unknown).
- **Pinned mode:** when link explicitly sets fingerprint/spiderX, preserve it (INCY/shared link fidelity).

### 4.4 XHTTP / REALITY specifics

- XHTTP: keep server-provided `path/host/mode`; modes include auto/packet-up/stream-up/stream-one (Xray). Do not force custom mode unless tested.
- REALITY: keep `sni`, `pbk`, `sid`, `spx`, `alpn` exact. Bad-net mitigation is via fragment/noise/retry, not by changing Reality crypto params.
- Vision (`xtls-rprx-vision`): TCP only; do not attach to XHTTP.

### 4.5 Hysteria2 Salamander (optional profile only)

From hysteria donor (`app/cmd/*`, `extras/v2/obfs`): `obfs.type=salamander`, `obfs.salamander.password=...`; URI uses `obfs=salamander&obfs-password=...`.
- Use only for `ghoststream-hy2` when server supports it.
- Helps where QUIC is allowed but payload-pattern traffic filtering exists.
- On bad mobile nets QUIC may be worse (loss/jitter); fallback to VLESS+Reality TCP/XHTTP.

### 4.6 Padding / jitter / session reuse

- **Padding/jitter:** implement via Xray FinalMask fragment delay (jitter range) + UDP noise; optional XHTTP/transport padding only if supported by selected Xray version. Keep jitter bounded.
- **Session reuse:** prefer keepalive/connection reuse at XHTTP/client level; reuse TLS/Reality session where Xray supports it naturally. Do not add custom stateful session tokens.
- **No app-level retransmission tunnel:** do not layer phantun/gohop-style custom tunnels inside app; rely on Xray/Hysteria2 native behavior.

## 5. INCY compatibility vs TASKO-only

### Must remain standard (INCY-compatible)

- `/sub/incy.txt?token=<TOKEN>` returns **plain VLESS links** (`vless://...`), one per line / subscription format INCY expects.
- Links must use standard fields INCY understands: `type`, `security=reality`, `sni`, `fp`, `pbk`, `sid`, `spx`, `flow=xtls-rprx-vision` (TCP), `encryption=none`, etc.
- `incy://import-subscription?url=...` remains valid (already used by worker).
- No `tasko://`/`ghoststream` envelope inside INCY subscription body.
- No custom JSON-only params that break standard parsers.

### TASKO Android-only (safe to add)

- `taskovpn://activate?token=...` (already).
- `taskovpn://import?url=...` and optional `tasko://` alias.
- `taskovpn://import?data=<ghoststream-bundle>` (local profile envelope).
- GhostStream mask presets / adaptive mode UI.
- Local FinalMask tuning (fragment/noise), fingerprint rotation policy, bad-net auto-profile.
- Node health reporting (`/api/node-report`) and snapshot prioritization (already planned/partially present per PROJECT_STATE).
- Any telemetryless local heuristics.

### Rule of thumb

If it goes to **INCY** or any third-party client: emit **standard vless:// / hy2:// only**.
If it stays inside **TASKO Android**: may use GhostStream envelope and local mask settings, but must resolve to standard Xray outbound config before connect.

## 6. Concrete implementation plan

### 6.1 Android (ShieldVPN)

1. **Profile model (no wire change)**
   - Add `GhostStreamProfile` (data class) for envelope `{v,type,transport,link,mask}`; parse/validate in Kotlin.
   - Keep `ProfileItem`/existing VLESS parser as the real source for outbound.

2. **Import paths**
   - Extend `UrlSchemeActivity`/`ShieldActivity` intent filters: accept `taskovpn://import?url=...` and `taskovpn://import?data=...` (+ optional `tasko://`).
   - `data=`: decode base64url JSON -> extract inner `vless://`/`hy2://`/subscription URL -> pass to existing `AngConfigManager.importBatchConfig()`.
   - Preserve existing `taskovpn://activate` behavior unchanged.

3. **Adaptive mask engine**
   - Add `ShieldNetworkQuality` (ConnectivityManager + handshake/RTT/error signals).
   - Add `ShieldMaskPolicy` mapping network class -> fragment/noise/fingerprint preset.
   - Apply via existing MMKV keys / CoreOutboundBuilder: `PREF_FRAGMENT_ENABLED`, `PREF_FRAGMENT_PACKETS`, `PREF_FRAGMENT_LENGTH`, `PREF_FRAGMENT_INTERVAL`, `PREF_FRAGMENT_MAXSPLIT`, and fingerprint pref.
   - Keep defaults safe; add "Auto (GhostStream)" toggle in Settings.

4. **CoreOutboundBuilder**
   - Reuse current `updateOutboundFragment()`; parameterize for profile presets.
   - For REALITY keep packets `1-3` default unless bad-net profile explicitly selects `tlshello`.
   - Do not change flow/security/sni/pbk/sid/spx logic.

5. **Diagnostics/UI**
   - Show active mask profile (`Wi-Fi`/`Mobile`/`Bad net`) and last failover reason in Shield screens (no technical noise by default; details in diagnostics screen).
   - Log only non-secret markers (no tokens/UUIDs/links).

6. **Tests**
   - Unit tests: GhostStream envelope parse/validate, scheme routing, mask policy selection, fragment preset mapping, INCY-link passthrough unchanged.
   - Manual ADB: import `taskovpn://import?data=...`, import sub URL, connect on Wi-Fi/mobile, confirm `tun0` and logcat no Reality/XHTTP errors.

### 6.2 Cloudflare sub generation (worker)

1. **Keep existing endpoints stable**
   - `/sub/auto_happ.txt?token=<lic>` -> VLESS (Android auto). 
   - `/sub/incy.txt?token=<lic>` -> VLESS TCP+Reality+Vision (INCY).
   - `/api/quick-key` / miniapp flows unchanged.

2. **Add branded wrapper endpoints (optional, backward-compatible)**
   - `/sub/tasko.txt?token=<lic>` (alias to auto_happ) or keep auto_happ as canonical.
   - `/api/profile/ghoststream?token=<lic>&format=json` returns GhostStream bundle JSON (links inside are standard vless://). For TASKO app only.
   - Never require CF Worker to proxy traffic; only generate/serve config.

3. **Node selection**
   - Continue aggregator/public-node pool + health/snapshot.
   - Prefer nodes with known-good Reality/XHTTP params; annotate latency/loss class.
   - Emit max N links, deduped, stable ordering by health.

4. **Safety**
   - Token/license validated as today; no secrets in URLs beyond existing token model.
   - Cache API for `/sub/*` (already noted in PROJECT_STATE) with short TTL.

### 6.3 Mini App

1. **Import buttons**
   - "Open in TASKO VPN": `taskovpn://import?url=<encoded /sub/auto_happ.txt?token=...>`.
   - "Open in INCY": existing `incy://import-subscription?url=<encoded /sub/incy.txt?token=...>` (already present).
   - Web fallback: show HTTPS sub URL + copy.

2. **Profile UX**
   - Show "GhostStream (auto)" as profile name; advanced users can pick "Bad network" preset.
   - Do not expose raw secrets; show only connection status/mode.

3. **No infra dependency**
   - Mini App hosted on CF Pages; API on CF Worker/D1; links point to existing sub endpoints.

## 7. Security / operational notes

- No secrets/tokens/UUIDs/private keys in docs, logs, commits, screenshots.
- Do not embed license token inside GhostStream `data=` bundles meant for sharing; use `url=` import or user-local activation.
- Public-node pool is untrusted: validate scheme/host/params, cap count, health-check, prefer known-good sources.
- Reality `spiderX`/SNI/pbk/sid must come from node config; never fabricate.
- Fragmentation/masking is a best-effort anti-filtering measure, not a cryptographic guarantee.

## 8. Implementation acceptance criteria (for later stages)

- TASKO Android imports `taskovpn://import?url=...` and `data=` bundle and connects.
- INCY import still works with unchanged `/sub/incy.txt` standard VLESS links.
- Existing `taskovpn://activate?token=...` unaffected.
- Bad-mobile profile changes only local Xray FinalMask/uTLS settings; no server changes required.
- No secrets in logs; build/tests pass.
