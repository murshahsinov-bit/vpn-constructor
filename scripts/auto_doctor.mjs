#!/usr/bin/env node
/**
 * TASKO VPN auto-doctor (free, scheduled).
 * - Uses @opencode/sdk (OpenCode.create) for agentic maintenance.
 * - Performs deterministic health checks and dead-source cleanup.
 * - Runs hygiene/tests/wrangler dry-run after changes.
 */
import fs from 'node:fs'
import path from 'node:path'
import { execSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const ROOT = path.resolve(__dirname, '..')
const SOURCES_FILE = path.join(ROOT, 'shared', 'free_sources.txt')
const SNAPSHOT_FILE = path.join(ROOT, 'generated', 'free_snapshot.json')

const ENDPOINTS = [
  'https://taskovpn-edge.tabasaranbusinessman.workers.dev/healthz',
  'https://taskovpn-edge.tabasaranbusinessman.workers.dev/api/plans',
  'https://taskovpn-sub.pages.dev/sub/healthz',
]

const CANDIDATE_SOURCES = [
  // Public GitHub raw lists (VLESS/REALITY/Hy2 mixes). Checked before adding.
  { name: 'gh:roosterkid/openproxylist-vless', url: 'https://raw.githubusercontent.com/roosterkid/openproxylist/main/VLESS_RAW.txt' },
  { name: 'gh:roosterkid/openproxylist-hy2', url: 'https://raw.githubusercontent.com/roosterkid/openproxylist/main/HY2_RAW.txt' },
  { name: 'gh:MatinGhanbari/v2ray-configs-vless', url: 'https://raw.githubusercontent.com/MatinGhanbari/v2ray-configs/main/subscriptions/v2ray/super-sub.txt' },
  { name: 'gh:barry-far/V2ray-Configs-main', url: 'https://raw.githubusercontent.com/barry-far/V2ray-Configs/main/Sub1.txt' },
  { name: 'gh:barry-far/V2ray-Configs-2', url: 'https://raw.githubusercontent.com/barry-far/V2ray-Configs/main/Sub2.txt' },
  { name: 'gh:Epodonios/v2ray-configs-all', url: 'https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/All_Configs_Sub.txt' },
  { name: 'gh:mrvcoder/V2rayCollector-mixed', url: 'https://raw.githubusercontent.com/mrvcoder/V2rayCollector/main/mixed_iran.txt' },
]

function log(msg) {
  const line = `[auto-doctor] ${msg}`
  console.log(line)
}

function sh(cmd, opts = {}) {
  log(`$ ${cmd}`)
  return execSync(cmd, { cwd: ROOT, stdio: 'inherit', ...opts })
}

function shText(cmd) {
  return execSync(cmd, { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8' })
}

async function fetchText(url, timeoutMs = 12000) {
  const ctrl = new AbortController()
  const t = setTimeout(() => ctrl.abort(), timeoutMs)
  try {
    const res = await fetch(url, {
      signal: ctrl.signal,
      headers: { 'user-agent': 'taskovpn-auto-doctor/1.0' },
    })
    const text = await res.text()
    return { ok: res.ok, status: res.status, text }
  } catch (e) {
    return { ok: false, status: 0, text: '', error: String(e?.message || e) }
  } finally {
    clearTimeout(t)
  }
}

function normalizeSourceLine(name, url) {
  return `${name}\t${url}`.trim()
}

function parseSources(text) {
  const out = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line || line.startsWith('#') || !line.includes('\t')) continue
    const [name, ...rest] = line.split('\t')
    const url = rest.join('\t').trim()
    if (name && url) out.push({ name: name.trim(), url })
  }
  return out
}

function hasUsefulLinks(text) {
  const lower = text.toLowerCase()
  return ['vless://', 'hysteria2://', 'hy2://', 'trojan://'].some(p => lower.includes(p))
}

async function checkEndpoints() {
  log('Checking endpoints health...')
  const results = []
  for (const url of ENDPOINTS) {
    const r = await fetchText(url, 10000)
    const ok = r.ok && (r.status >= 200 && r.status < 400)
    results.push({ url, ok, status: r.status })
    log(`endpoint ${ok ? 'OK' : 'FAIL'} ${r.status} ${url}`)
  }
  return results
}

async function pruneDeadSources() {
  log('Auditing shared/free_sources.txt for dead/empty sources...')
  if (!fs.existsSync(SOURCES_FILE)) {
    log('shared/free_sources.txt not found, skip')
    return { removed: [], kept: 0 }
  }
  const original = fs.readFileSync(SOURCES_FILE, 'utf8')
  const lines = original.split(/\r?\n/)
  const kept = []
  const removed = []
  for (const line of lines) {
    const raw = line.trimEnd()
    const trimmed = raw.trim()
    if (!trimmed || trimmed.startsWith('#') || !trimmed.includes('\t')) {
      kept.push(raw)
      continue
    }
    const [name, ...rest] = raw.split('\t')
    const url = rest.join('\t').trim()
    const r = await fetchText(url, 8000)
    const deadHttp = [404, 410, 500, 502, 503].includes(r.status)
    const empty = r.ok && !hasUsefulLinks(r.text)
    if (deadHttp || empty) {
      removed.push({ name: (name || '').trim(), url, status: r.status, reason: deadHttp ? 'http' : 'empty' })
      log(`remove dead source: ${r.status} ${url}`)
    } else {
      // transient errors (0) are kept to avoid false deletions
      kept.push(raw)
    }
  }
  if (removed.length > 0) {
    fs.writeFileSync(SOURCES_FILE, kept.join('\n').replace(/\n*$/, '\n'), 'utf8')
  }
  log(`source audit done: kept=${kept.filter(l=>l.trim() && !l.trim().startsWith('#')).length} removed=${removed.length}`)
  return { removed, kept: kept.length }
}

async function addFreshSources() {
  log('Checking candidate fresh sources (VLESS/REALITY/HY2)...')
  if (!fs.existsSync(SOURCES_FILE)) return { added: [] }
  const current = fs.readFileSync(SOURCES_FILE, 'utf8')
  const existing = new Set(parseSources(current).map(s => s.url.trim()))
  const lines = current.split(/\r?\n/)
  const added = []
  for (const cand of CANDIDATE_SOURCES) {
    if (existing.has(cand.url)) continue
    const r = await fetchText(cand.url, 12000)
    if (!r.ok || !hasUsefulLinks(r.text)) {
      log(`candidate skip ${r.status} ${cand.url}`)
      continue
    }
    lines.push(normalizeSourceLine(cand.name, cand.url))
    existing.add(cand.url)
    added.push(cand)
    log(`candidate added ${cand.url}`)
  }
  if (added.length > 0) {
    const cleaned = lines.filter((l, i, arr) => !(l.trim() === '' && arr[i - 1]?.trim() === ''))
    fs.writeFileSync(SOURCES_FILE, cleaned.join('\n').replace(/\n*$/, '\n'), 'utf8')
  }
  log(`fresh source discovery: added=${added.length}`)
  return { added }
}

function runChecks() {
  log('Running required checks...')
  sh('python scripts/check_text_hygiene.py')
  sh('python -m pytest tests -q')
  try {
    sh('npx --yes wrangler@4 deploy --dry-run --config cloudflare/wrangler.toml')
  } catch (e) {
    log(`wrangler dry-run warning (non-fatal): ${e?.message || e}`)
  }
}

async function runOpenCodeDoctor() {
  // Required by task: use @opencode/sdk OpenCode.create() and close().
  // The agentic step is best-effort: deterministic checks still run regardless.
  let OpenCode
  try {
    // Prefer isolated install under tools/doctor.
    const localSdk = path.join(ROOT, 'tools', 'doctor', 'node_modules', '@opencode-ai', 'sdk', 'dist', 'index.js')
    const localSdk2 = path.join(ROOT, 'tools', 'doctor', 'node_modules', '@opencode', 'sdk', 'dist', 'index.js')
    if (fs.existsSync(localSdk2)) {
      ({ OpenCode } = await import(pathToFileURL(localSdk2).href))
    } else if (fs.existsSync(localSdk)) {
      ({ OpenCode } = await import(pathToFileURL(localSdk).href))
    } else {
      ({ OpenCode } = await import('@opencode/sdk'))
    }
  } catch (e) {
    log(`OpenCode SDK import failed: ${e?.message || e}`)
    return { ran: false, reason: 'sdk_import_failed' }
  }

  const model = process.env.OPENCODE_DOCTOR_MODEL || 'opencode/gpt-5-nano'
  const prompt = [
    'You are TASKO VPN auto-doctor.',
    'Goal: keep free node sources healthy for RF users (VLESS+REALITY and Hysteria2).',
    'Rules: no secrets, no paid APIs, no forbidden words in user-facing text.',
    'Tasks:',
    '1) Inspect shared/free_sources.txt and generated/free_snapshot.json.',
    '2) If you find obviously dead/useless source URLs, remove them from shared/free_sources.txt.',
    '3) If possible, add a few fresh PUBLIC GitHub raw lists with VLESS/REALITY/HY2 nodes for RF.',
    '4) Do not touch secrets, .secrets, opencode.json, .opencode, protocol-donors.',
    '5) Make minimal safe edits only. Return a short report.',
  ].join('\n')

  log(`Starting OpenCode SDK doctor (model=${model})...`)
  let host
  try {
    host = await OpenCode.create()
    const session = await host.sessions.create({ location: { directory: ROOT } })
    // Best-effort model selection; prompt API accepts text.
    try {
      if (host.sessions.switchModel) {
        const [providerID, ...rest] = model.split('/')
        const modelID = rest.join('/')
        if (providerID && modelID) {
          await host.sessions.switchModel({ sessionID: session.id, providerID, modelID })
        }
      }
    } catch (e) {
      log(`model switch warning: ${e?.message || e}`)
    }
    const result = await host.sessions.prompt({ sessionID: session.id, text: prompt })
    log('OpenCode SDK doctor prompt completed.')
    return { ran: true, sessionID: session.id, resultType: typeof result }
  } catch (e) {
    log(`OpenCode SDK doctor failed (continuing with deterministic checks): ${e?.message || e}`)
    return { ran: false, reason: String(e?.message || e) }
  } finally {
    try {
      if (host) await host.close()
    } catch (e) {
      log(`OpenCode close warning: ${e?.message || e}`)
    }
  }
}

async function main() {
  log(`root=${ROOT}`)
  const endpointResults = await checkEndpoints()
  const pruned = await pruneDeadSources()
  const added = await addFreshSources()
  const sdk = await runOpenCodeDoctor()
  if (!sdk.ran) {
    log(`OpenCode unavailable (${sdk.reason || 'unknown'}). Running deterministic fallback audit.`)
    // Fallback audit: endpoint health + dead-source cleanup (no OpenCode dependency).
    const fallbackEndpoints = await checkEndpoints()
    const fallbackPruned = await pruneDeadSources()
    log(`fallback audit: endpoints=${fallbackEndpoints.filter(x=>x.ok).length}/${fallbackEndpoints.length} removed=${fallbackPruned.removed.length}`)
  }

  // Re-run deterministic prune after agentic step in case it added junk.
  const pruned2 = await pruneDeadSources()

  runChecks()

  const report = {
    ok: true,
    endpoints: endpointResults,
    removed_sources: pruned.removed.length + pruned2.removed.length,
    added_sources: added.added.length,
    sdk,
    snapshot_exists: fs.existsSync(SNAPSHOT_FILE),
  }
  console.log(JSON.stringify(report, null, 2))
}

main().catch((e) => {
  console.error('[auto-doctor] FATAL:', e?.stack || e)
  process.exit(1)
})
