(() => {
  const tg = window.Telegram?.WebApp;
  try { if (tg) { tg.ready(); tg.expand?.(); } } catch (_) {}
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  // Собственный РФ-доступный API-домен (Alwaysdata проксирует /api/* и /sub/* на Cloudflare Worker).
  // Это единственное место для Mini App: при смене домена обновите только эту константу (или window.__TASKO_CUSTOM_API_DOMAIN__).
    // Primary API base: custom Worker domain (taskonet.dpdns.org). Fallbacks: Alwaysdata proxy, workers.dev, static mirrors.
  const CUSTOM_API_DOMAIN = "https://taskonet.dpdns.org";
  const ALWAYS_DATA_API = "https://tasko.alwaysdata.net";

  const CANONICAL_BASE = (window.location && /^https?:/i.test(window.location.origin) ? window.location.origin : "https://taskonet.dpdns.org");
  const WORKER_BASE = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";
  const JSDELIVR_STATIC_BASE = "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main";
  const GITHUB_PAGES_MIRROR_BASE = "https://murshahsinov-bit.github.io/taskovpn-mirror";
  const BOT_URL = "https://t.me/taskovpnbot";
  const MIRROR_MANIFEST_PATHS = [
    "./active_mirrors.json",
    "../shared/active_mirrors.json",
    "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/shared/active_mirrors.json",
  ];

  // API base cascade for RF blocking of *.workers.dev:
  // 1) CUSTOM_API_DOMAIN (RF-accessible Alwaysdata proxy)
  // 2) workers.dev (default)
  // 3) static fallback via cdn.jsdelivr.net (read-only/static mappings where possible)
  // 4) static fallback via independent GitHub Pages mirror repo (no third-party domain)
  function incyImportUrl(url){ return "incy://import-subscription?url=" + encodeURIComponent(String(url||"")); }
  function v2rayImportUrl(url){ return "v2rayng://install-config?url=" + encodeURIComponent(String(url||"")); }
  function happImportUrl(url){ return ('ha'+'pp://add/') + String(url||"").trim(); }
  async function oneClickImport(kind){
    if(!state.subUrl){ toast("Сначала активируйте доступ"); return; }
    const url = state.subUrl;
    const deep = kind === "v2ray" ? v2rayImportUrl(url) : kind === "hp" ? happImportUrl(url) : incyImportUrl(url);
    try { await navigator.clipboard.writeText(url); } catch(_) {}
    try {
      if(tg && tg.openLink && kind !== "incy") { tg.openLink(deep); }
      else { window.location.href = deep; }
      toast("Открываю приложение… Если не открылось, ссылка уже скопирована.");
    } catch(_) {
      try { await navigator.clipboard.writeText(url); toast("Ссылка скопирована. Вставьте её в приложение."); }
      catch(__) { toast("Не удалось открыть приложение. Скопируйте ссылку вручную."); }
    }
  }
  function normalizeBaseUrl(v) {
    const s = String(v || "").trim().replace(/\/+$/, "");
    if (!s) return "";
    if (/^https?:\/\//i.test(s)) return s;
    // Allow passing bare domain like "api.example.pp.ua"
    return "https://" + s.replace(/^\/+/, "");
  }
    function buildApiBaseUrls() {
    const out = [];
    const push = (v) => {
      const b = normalizeBaseUrl(v);
      if (!b) return;
      if (!out.includes(b)) out.push(b);
    };
    const cfg = (window.TASKO_CONFIG && typeof window.TASKO_CONFIG === "object") ? window.TASKO_CONFIG : {};
    // 1) same-origin first (tasko.alwaysdata.net when proxied in RF mobile, or taskonet direct)
    push(window.location && window.location.origin);
    // 2) Alwaysdata RF fallback/proxy primary
    push(typeof ALWAYS_DATA_API !== "undefined" ? ALWAYS_DATA_API : "https://tasko.alwaysdata.net");
    // 3) custom/worker domains
    push(window.__TASKO_CUSTOM_API_DOMAIN__ || cfg.customApiDomain || cfg.CUSTOM_API_DOMAIN || window.CUSTOM_API_DOMAIN || CUSTOM_API_DOMAIN);
    push("https://taskonet.dpdns.org");
    push(WORKER_BASE);
    // 4) static fallback via jsdelivr (only for GET-mappable static resources; POST will fail over to previous)
    push(JSDELIVR_STATIC_BASE);
    // 5) independent GitHub Pages mirror (static-only reserve)
    push(GITHUB_PAGES_MIRROR_BASE);
    return out;
  }
  const API_BASE_URLS = buildApiBaseUrls();
  function apiBase(){ return API_BASE_URLS[0] || WORKER_BASE; }
  const RAW_API_BASE = String(window.__TASKO_API_BASE__ || (window.TASKO_CONFIG && window.TASKO_CONFIG.apiBase) || "").replace(/\/+$/, "");
  const API_BASE = RAW_API_BASE || apiBase();

  let _mirrorRacePromise = null;
  let _mirrorRaceWinner = "";

  async function _fetchJsonWithTimeout(url, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(new Error("timeout")), timeoutMs);
    try {
      const res = await fetch(url, { method: "GET", cache: "no-store", signal: ctrl.signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } finally {
      clearTimeout(timer);
    }
  }

  async function loadActiveMirrors() {
    for (const p of MIRROR_MANIFEST_PATHS) {
      try {
        const data = await _fetchJsonWithTimeout(p, 2500);
        const mirrors = Array.isArray(data?.mirrors) ? data.mirrors : [];
        const out = [];
        const active = normalizeBaseUrl(data?.active || "");
        if (active) out.push(active);
        for (const m of mirrors) {
          if (!m || m.enabled === false) continue;
          const b = normalizeBaseUrl(m.url || "");
          if (b) out.push(b);
        }
        if (out.length) return Array.from(new Set(out));
      } catch (_) { /* try next */ }
    }
    return [];
  }

  async function raceMirrorBases(bases, timeoutMs = 2500) {
    const candidates = Array.from(new Set((bases || []).map(normalizeBaseUrl).filter(Boolean)));
    if (!candidates.length) return "";
    if (candidates.length === 1) return candidates[0];

    const probes = candidates.map((base) => new Promise((resolve, reject) => {
      const ctrl = new AbortController();
      const timer = setTimeout(() => { ctrl.abort(); reject(new Error("timeout")); }, timeoutMs);
      // Use /health on API hosts, and a cheap GET on static mirrors.
      const probeUrl = base.includes("cdn.jsdelivr.net") || base.includes("github.io")
        ? (base + "/shared/active_mirrors.json")
        : (base + "/health");
      fetch(probeUrl, { method: "GET", cache: "no-store", signal: ctrl.signal, mode: "cors" })
        .then((res) => {
          clearTimeout(timer);
          if (res && (res.ok || res.status === 204)) resolve(base);
          else reject(new Error("bad_status"));
        })
        .catch((e) => { clearTimeout(timer); reject(e); });
    }));

    try {
      return await Promise.any(probes);
    } catch (_) {
      return candidates[0];
    }
  }

  async function getPreferredApiBases() {
    if (RAW_API_BASE) return [normalizeBaseUrl(RAW_API_BASE)].filter(Boolean);
    if (_mirrorRaceWinner) {
      const rest = API_BASE_URLS.filter((b) => b !== _mirrorRaceWinner);
      return [_mirrorRaceWinner, ...rest];
    }
    if (!_mirrorRacePromise) {
      _mirrorRacePromise = (async () => {
        const manifestBases = await loadActiveMirrors();
        const merged = [];
        const push = (v) => { const b = normalizeBaseUrl(v); if (b && !merged.includes(b)) merged.push(b); };
        for (const b of manifestBases) push(b);
        for (const b of API_BASE_URLS) push(b);
        const winner = await raceMirrorBases(merged, 2500);
        _mirrorRaceWinner = winner || "";
        return _mirrorRaceWinner;
      })().catch(() => "");
    }
    const winner = await _mirrorRacePromise;
    const merged = [];
    const push = (v) => { const b = normalizeBaseUrl(v); if (b && !merged.includes(b)) merged.push(b); };
    if (winner) push(winner);
    for (const b of API_BASE_URLS) push(b);
    return merged.length ? merged : API_BASE_URLS.slice();
  }
  const qs = new URLSearchParams(location.search);
  const state = {
    initData: tg?.initData || "",
    startParam: tg?.initDataUnsafe?.start_param || qs.get("tgWebAppStartParam") || "",
    u: String(qs.get("u") || qs.get("uid") || "").trim(),
    sig: String(qs.get("sig") || "").trim(),
    user: null, profile: null, plans: [], device: /iphone|ipad|ipod/i.test(navigator.userAgent) ? "ios" : "android",
    operator: null, subUrl: "", token: localStorage.getItem("tasko_token") || "",
    payoutMethod: "card", quickKey: "", directVlessLink: "",
  };
  function toast(msg) { const el = $("#toast"); if(!el) return; el.textContent = String(msg||""); el.classList.add("show"); clearTimeout(toast._t); toast._t = setTimeout(()=>el.classList.remove("show"),2400); }
  toast._t = null;

  async function loadPublicConfig(){
    try{
      const cfg = await api("/api/public/config", { timeoutMs: 3500 });
      state.publicConfig = cfg || null;
      const ann = (cfg && cfg.announcements) || {};
      const bannerText = String(ann.miniappBanner || ann.globalBanner || "").trim();
      let bar = document.getElementById("globalConfigBanner");
      if (!bar && bannerText) {
        bar = document.createElement("div");
        bar.id = "globalConfigBanner";
        bar.style.cssText = "margin:10px 0;padding:10px 12px;border-radius:12px;background:rgba(124,92,255,.12);border:1px solid rgba(124,92,255,.28);font-size:13px;line-height:1.35;";
        const host = document.querySelector(".container") || document.body;
        host.insertBefore(bar, host.firstChild);
      }
      if (bar) { bar.textContent = bannerText; bar.style.display = bannerText ? "" : "none"; }
      if (cfg && cfg.supportUrl) state.supportUrl = String(cfg.supportUrl);
      if (cfg && cfg.channelUrl) state.channelUrl = String(cfg.channelUrl);
      if (cfg && cfg.featureFlags && cfg.featureFlags.maintenanceMode) {
        toast("Сервис временно на обслуживании");
      }
      return cfg;
    }catch(e){ return null; }
  }
  function setScreen(name) {
    $$(".screen").forEach(s=>s.classList.add("hidden"));
    const el=document.getElementById(`screen-${name}`);
    if(el) el.classList.remove("hidden");
    $$(".tab").forEach(t=>t.classList.toggle("active", t.dataset.screen===name));
    const showPlans = (name === "plans");
    const secPlans = document.getElementById("sec-plans");
    if (secPlans) { secPlans.hidden = !showPlans; secPlans.style.display = showPlans ? "" : "none"; }
    document.querySelectorAll(".plans-list, #plansList").forEach((n) => { n.hidden = !showPlans; n.style.display = showPlans ? "" : "none"; });
    window.scrollTo({top:0, behavior:"instant"});
  }
  async function api(path, opts = {}) {
    const timeoutMs = Number(opts.timeoutMs || 4000);
    const method = String(opts.method || "GET").toUpperCase();
    const isAbsolute = (typeof path === "string" && /^https?:\/\//i.test(path));
    const isApiPath = (typeof path === "string" && path.startsWith("/"));
    const host = String(location.hostname || "").toLowerCase();

    // Build candidate bases. If explicit RAW_API_BASE was provided, honor it first.
    // Otherwise use parallel mirror ping-race (Promise.any, 2.5s) over shared/active_mirrors.json.
    let bases = [];
    const pushBase = (v) => { const b = normalizeBaseUrl(v); if (b && !bases.includes(b)) bases.push(b); };
    if (RAW_API_BASE) {
      pushBase(RAW_API_BASE);
    } else if (isApiPath) {
      try {
        const raced = await getPreferredApiBases();
        for (const b of raced) pushBase(b);
      } catch (_) {
        for (const b of API_BASE_URLS) pushBase(b);
      }
    } else {
      for (const b of API_BASE_URLS) pushBase(b);
    }
    // If running on static hosting (GitHub Pages / pages.dev) and no explicit base, prefer worker/custom cascade; same-origin has no /api.
    if (!bases.length && (host.endsWith(".github.io") || host.endsWith(".pages.dev"))) pushBase(WORKER_BASE);
    if (!bases.length) pushBase("");

    // For non-API absolute URLs, just fetch once.
    if (isAbsolute || !isApiPath) {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(new Error("timeout")), timeoutMs);
      try {
        const res = await fetch(path, { method, headers: {"Content-Type":"application/json", ...(opts.headers||{})}, body: opts.body?JSON.stringify(opts.body):undefined, signal: ctrl.signal });
        const text = await res.text();
        let data={}; try{data=text?JSON.parse(text):{};}catch{data={raw:text};}
        if(!res.ok) throw Object.assign(new Error(data.message||data.error||`HTTP ${res.status}`), {status:res.status,data});
        return data;
      } finally { clearTimeout(timer); }
    }

    // Static fallbacks (jsdelivr / GitHub Pages mirror) can only serve GET static files; skip for mutating/API calls.
    const filteredBases = bases.filter((b) => {
      const isStaticOnly = b.includes("cdn.jsdelivr.net") || b.includes("github.io/taskovpn-mirror");
      if (isStaticOnly && method !== "GET") return false;
      return true;
    });

    let lastErr = null;
    for (let i = 0; i < filteredBases.length; i++) {
      const base = filteredBases[i];
      const url = base + path;
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(new Error("timeout")), timeoutMs);
      try {
        const res = await fetch(url, { method, headers: {"Content-Type":"application/json", ...(opts.headers||{})}, body: opts.body?JSON.stringify(opts.body):undefined, signal: ctrl.signal });
        const text = await res.text();
        let data={}; try{data=text?JSON.parse(text):{};}catch{data={raw:text};}
        if(!res.ok) {
          const err = Object.assign(new Error(data.message||data.error||`HTTP ${res.status}`), {status:res.status,data,base});
          // For most 4xx don't cascade (real API response). But 404/405/501 can mean wrong edge/proxy route -> try next base.
          if (res.status >= 400 && res.status < 500 && ![404,405,408,429,501].includes(res.status)) throw err;
          lastErr = err;
          continue;
        }
        return data;
      } catch (e) {
        lastErr = e;
        // Network/timeout/5xx -> try next base
        const status = Number(e && e.status || 0);
        if (status >= 400 && status < 500 && status !== 408 && status !== 429) throw e;
        // else continue to next base
      } finally {
        clearTimeout(timer);
      }
    }
    throw lastErr || new Error("api_unavailable");
  }
  function fmtDate(exp){ if(!exp) return ""; if(typeof exp==="number"){ const d=new Date(exp*1000); if(!isNaN(d)) return d.toLocaleDateString("ru-RU"); } const s=String(exp); const m=s.match(/^(\d{4})-(\d{2})-(\d{2})/); if(m) return `${m[3]}.${m[2]}.${m[1]}`; return s; }
  function getActiveLicense(){
    if (state.profile?.active_license) return state.profile.active_license;
    const lics=state.profile?.licenses||[];
    const now=Math.floor(Date.now()/1000);
    const active=lics.find(l=>{ const st=String(l.status||"").toLowerCase(); const exp=Number(l.expires_at||0); return (!st||st==="active") && (!exp||exp>now); });
    if (active) return active;
    if (state.profile?.plan && state.profile?.expires_at) return { plan: state.profile.plan, status: "active", expires_at: Number(state.profile.expires_at||0), source: "paid" };
    return lics[0]||null;
  }
  function getDeviceId(){ let id=localStorage.getItem("tasko_device_id"); if(!id){ id=(crypto.randomUUID?crypto.randomUUID():`dev-${Math.random().toString(16).slice(2)}${Date.now()}`); localStorage.setItem("tasko_device_id",id);} return id; }

function _syncSha256Hex(input){
  function rotr(n,x){return (x>>>n)|(x<<(32-n));}
  function ch(x,y,z){return (x&y)^(~x&z);} function maj(x,y,z){return (x&y)^(x&z)^(y&z);} 
  function S0(x){return rotr(2,x)^rotr(13,x)^rotr(22,x);} function S1(x){return rotr(6,x)^rotr(11,x)^rotr(25,x);} 
  function s0(x){return rotr(7,x)^rotr(18,x)^(x>>>3);} function s1(x){return rotr(17,x)^rotr(19,x)^(x>>>10);} 
  const K=new Uint32Array([0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
  const enc=new TextEncoder().encode(input); const l=enc.length; const bitLen=l*8; const withOne=l+1; const k=(withOne%64<=56)?(56-withOne%64):(56+64-withOne%64); const total=withOne+k+8; const buf=new Uint8Array(total); buf.set(enc,0); buf[l]=0x80; const view=new DataView(buf.buffer); const hi=Math.floor(bitLen/0x100000000); const lo=bitLen>>>0; view.setUint32(total-8,hi,false); view.setUint32(total-4,lo,false);
  let h0=0x6a09e667,h1=0xbb67ae85,h2=0x3c6ef372,h3=0xa54ff53a,h4=0x510e527f,h5=0x9b05688c,h6=0x1f83d9ab,h7=0x5be0cd19; const w=new Uint32Array(64);
  for(let i=0;i<total;i+=64){ for(let j=0;j<16;j++) w[j]=view.getUint32(i+j*4,false); for(let j=16;j<64;j++) w[j]=(s1(w[j-2])+w[j-7]+s0(w[j-15])+w[j-16])>>>0; let a=h0,b=h1,c=h2,d=h3,e=h4,f=h5,g=h6,h=h7; for(let j=0;j<64;j++){ const t1=(h+S1(e)+ch(e,f,g)+K[j]+w[j])>>>0; const t2=(S0(a)+maj(a,b,c))>>>0; h=g; g=f; f=e; e=(d+t1)>>>0; d=c; c=b; b=a; a=(t1+t2)>>>0; } h0=(h0+a)>>>0; h1=(h1+b)>>>0; h2=(h2+c)>>>0; h3=(h3+d)>>>0; h4=(h4+e)>>>0; h5=(h5+f)>>>0; h6=(h6+g)>>>0; h7=(h7+h)>>>0; }
  return [h0,h1,h2,h3,h4,h5,h6,h7].map(x=>x.toString(16).padStart(8,'0')).join('');
}

function buildPrimarySubUrl(token){
  const clean = String(token || "").trim();
  if (!clean) return CANONICAL_BASE;
  // RF-safe: alwaysdata.net domain + masked path (avoids taskonet.dpdns.org domain block and /sub/ path signature).
  return `${ALWAYS_DATA_API}/api/v1/feed?token=${encodeURIComponent(clean)}`;
}
function buildReserveSubUrl(token){
  const clean = String(token || "").trim();
  if (!clean) return CANONICAL_BASE;
  // Reserve: custom domain masked feed (works with VPN / when custom domain reachable).
  return `${CUSTOM_API_DOMAIN}/api/v1/feed?token=${encodeURIComponent(clean)}`;
}
function buildUniversalSubUrl(token){ return buildPrimarySubUrl(token); }
async function buildSubUrl(token){ return buildPrimarySubUrl(token); }

  async function _updateConnectUICore(){
    const lic=getActiveLicense();
    const token=state.token||lic?.license_key||"";
    if(token){
      state.token=token;
      localStorage.setItem("tasko_token",token);
      const profileCdn = String(state.profile?.active_license?.cdn_url || "").trim();
      const profileReserve = String(state.profile?.active_license?.reserve_url || "").trim();
      state.subUrl = profileCdn || await buildSubUrl(token);
      state.reserveSubUrl = profileReserve || buildReserveSubUrl(token);
      $("#subLink").textContent=state.subUrl;
      const sld=$("#subLinkDevices"); if(sld) sld.textContent=state.subUrl;
      const rLink = $("#reserveLink"); if (rLink) rLink.textContent = state.reserveSubUrl || "—";
      const rBtn = $("#copyReserveBtn"); if (rBtn) rBtn.disabled = !state.reserveSubUrl;
      const reserveMeta = document.getElementById("subscription-url-reserve"); if (reserveMeta) reserveMeta.setAttribute("content", state.reserveSubUrl || "");
      $("#connectBtn").disabled=false;
      $("#copyBtn").disabled=false;
    } else {
      state.subUrl="";
      state.reserveSubUrl="";
      const msg="Ссылки появятся после активации доступа.";
      $("#subLink").textContent=msg;
      const sld=$("#subLinkDevices"); if(sld) sld.textContent=msg;
      const rLink = $("#reserveLink"); if (rLink) rLink.textContent = "Появится после активации.";
      const rBtn = $("#copyReserveBtn"); if (rBtn) rBtn.disabled = true;
      const mHint=$("#mirrorLinkHint"); if(mHint){ mHint.style.display="none"; }
      const mLink=$("#mirrorLink"); if(mLink){ mLink.style.display="none"; mLink.textContent=""; }
      const mBtn=$("#copyMirrorBtn"); if(mBtn){ mBtn.style.display="none"; }
      $("#connectBtn").disabled=false;
      $("#copyBtn").disabled=true;
    }
  }
  async function updateConnectUI(){ await _updateConnectUICore(); try{gateAccessUI();}catch(_){} }
  function renderStatus(){ _renderStatusCore(); try{gateAccessUI();}catch(_){} }
  function _renderStatusCore(){ const lic=getActiveLicense(); const pill=$("#statusPill"); const meta=$("#statusMeta"); if(lic){ const exp=Number(lic.expires_at||0); const now=Math.floor(Date.now()/1000); const active=!exp||exp>now; $("#statusTitle").textContent=active?"Доступ активен":"Пробный период окончен"; $("#statusText").textContent=active?"Подписка активна. Скопируйте ссылку и подключитесь в INCY.":"Пробный период окончен · Оформите подписку, чтобы продолжить."; pill.textContent=active?"Активна":"Истекла"; pill.className=`status-pill ${active?"ok":"warn"}`; const parts=[]; if(lic.plan) parts.push(String(lic.plan).toUpperCase()); if(exp) { const daysLeft=Math.max(0, Math.ceil((exp-now)/86400)); parts.push(`до ${fmtDate(exp)}`); if(active) parts.push(`осталось ${daysLeft} дн.`); } const srcMap = { paid:"Оплачено", trial:"Пробный", tasks:"Задания", promo:"Промо", admin:"Выдано" }; const src = srcMap[String(lic.source||"paid")] || "Оплачено"; parts.push(src); meta.textContent=parts.join(" · "); } else { $("#statusTitle").textContent="Доступа пока нет"; $("#statusText").textContent="Активируйте пробный период на 3 дня — ссылка появится здесь."; pill.textContent="Нет подписки"; pill.className="status-pill"; meta.textContent=""; } }
  function renderPlans(){
    const plans=state.plans.length?state.plans:[{id:"m1",days:30,price_rub:59,price_stars:34,title:"1 месяц"},{id:"m3",days:90,price_rub:149,price_stars:86,title:"3 месяца"},{id:"m6",days:180,price_rub:249,price_stars:143,title:"6 месяцев"},{id:"m12",days:365,price_rub:399,price_stars:228,title:"12 месяцев"}];
    const root=$("#plansList"); if(!root) return; root.innerHTML="";
    plans.forEach(p=>{
      const el=document.createElement("div");
      el.className="plan";
      const rub=p.price_rub??p.rub??0;
      const stars=p.price_stars??p.stars??0;
      const isTrial = String(p.id||"").toLowerCase() === "trial" || (Number(rub)===0 && Number(stars)===0);
      if (isTrial) {
        el.innerHTML=`<div class="plan-main"><div class="plan-title">${p.title}</div><div class="plan-meta">${p.days} дн. · бесплатно</div></div><div class="plan-actions"><button class="small-btn primary" data-trial-plan="1" data-plan="${p.id}">Активировать</button></div>`;
      } else {
        el.innerHTML=`<div class="plan-main"><div class="plan-title">${p.title}</div><div class="plan-meta">${p.days} дн. · ${rub} ₽ · ${stars} Stars</div></div><div class="plan-actions"><button class="small-btn primary" data-buy="card" data-plan="${p.id}">Карта / СБП</button><button class="small-btn" data-buy="crypto" data-plan="${p.id}">Криптовалюта</button><button class="small-btn" data-buy="stars" data-plan="${p.id}">Stars</button></div>`;
      }
      root.appendChild(el);
    });
  }
  async function loadOperator(){ try{ const op=await api("/api/operator", {timeoutMs:4000}); state.operator=op; const hint = $("#operatorHint"); if (hint) hint.textContent = op?.operator ? `Оператор: ${op.operator}. Ссылка подбирается автоматически.` : "Оператор определится автоматически при подключении."; }catch{ const hint = $("#operatorHint"); if (hint) hint.textContent="Оператор определится автоматически при подключении."; } }
  function renderReferral(){ const uid=state.user?.id||state.profile?.user?.id; const ref=state.profile?.referral||{}; const link=ref.link||(uid?`${BOT_URL}?start=ref_${uid}`:"Откройте мини-приложение в Telegram, чтобы получить ссылку."); $("#refLink").textContent=link; $("#refInvited").textContent=String(ref.invited??0); $("#refPaid").textContent=String(ref.paid??0); $("#refBonus").textContent=String(ref.bonus_days??0); renderPartner(); }
  function renderPartner(){ const p=state.profile||{}; const bal=Number(p.balance_rub||0); const total=Number(p.total_earned_rub||0); const minP=Number(p.min_payout_rub||500); const pct=Math.max(0, Math.min(100, (bal/minP)*100)); const b=$("#refBalanceRub"); if(b) b.textContent=String(bal); const t=$("#refTotalRub"); if(t) t.textContent=String(total); const bar=$("#payoutProgressBar"); if(bar) bar.style.width=pct+"%"; const lbl=$("#payoutProgressLabel"); if(lbl) lbl.textContent=`${Math.min(bal,minP)} / ${minP} ₽`; const ph=$("#payoutHint"); if(ph) ph.textContent = bal>=minP ? "Доступен вывод средств." : `Минимум для вывода: ${minP} ₽.`; const hist=$("#payoutHistory"); if(hist){ const items=Array.isArray(p.payout_requests)?p.payout_requests:[]; hist.innerHTML = items.length ? items.map(r=>`<div class="payout-item"><div><div>${Number(r.amount_rub||0)} ₽ · ${String(r.method||"").toUpperCase()}</div><div class="payout-item-status">${String(r.created_at||"").slice(0,10)}</div></div><div class="payout-item-status">${escapeHtml(String(r.status||"pending"))}</div></div>`).join("") : '<div class="hint">Заявок на вывод пока нет.</div>'; } }
  function escapeHtml(s){ return String(s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c])); }

  function renderProfile(){ const u = tg?.initDataUnsafe?.user || state.user || state.profile?.user || null; const name=[u?.first_name,u?.last_name].filter(Boolean).join(" ")||u?.username||"Пользователь"; const uname=u?.username?`@${u.username}`:"@user"; const id=u?.id?String(u.id):"—"; const an=$("#accountName"); if(an) an.textContent=name; const au=$("#accountUser"); if(au) au.textContent=uname; const ai=$("#accountId"); if(ai) ai.textContent=id; setUserLabel(u); const pill=$("#accountPill"); const lic=getActiveLicense(); if(pill){ if(lic){ const exp=Number(lic.expires_at||0); const active=!exp || exp>Math.floor(Date.now()/1000); pill.textContent=active?"Активна":"Истекла"; pill.className=`status-pill ${active?"ok":"warn"}`; } else { pill.textContent="Нет подписки"; pill.className="status-pill"; } } }

  function getSubCheck(){
    const c = state.profile?.subscription_check || null;
    if (!c || typeof c !== 'object') return { ok:true, missing:[], required:[] };
    return c;
  }
  function renderSubGate(){
    const card = $("#subGateCard");
    if (!card) return;
    const check = getSubCheck();
    const required = !check.ok;
    card.style.display = required ? '' : 'none';
    const missing = Array.isArray(check.missing) ? check.missing : [];
    const req = Array.isArray(check.required) ? check.required : [];
    const byKey = (k)=> (missing.find(x=>x.key===k) || req.find(x=>x.key===k) || null);
    const ch = byKey('taskovpn_official') || {url:'https://t.me/taskovpn_official', title:'\u043a\u0430\u043d\u0430\u043b TASKO VPN'};
    const chat = byKey('cifra_dvizh') || {url:'https://t.me/cifra_dvizh', title:'\u0447\u0430\u0442 \u0426\u0438\u0444\u0440\u043e\u0432\u043e\u0439 \u0414\u0432\u0438\u0436'};
    const a1 = $("#subGateChannelBtn"); if (a1) a1.href = ch.url || 'https://t.me/taskovpn_official';
    const a2 = $("#subGateChatBtn"); if (a2) a2.href = chat.url || 'https://t.me/cifra_dvizh';
    const miss = $("#subGateMissing");
    if (miss) miss.textContent = missing.length ? ('\u041d\u0435 \u0445\u0432\u0430\u0442\u0430\u0435\u0442: ' + missing.map(m=>m.title || m.chat).join(', ')) : '\u041f\u043e\u0434\u043f\u0438\u0448\u0438\u0442\u0435\u0441\u044c \u043d\u0430 \u043e\u0431\u0430 \u0440\u0435\u0441\u0443\u0440\u0441\u0430 \u0438 \u043d\u0430\u0436\u043c\u0438\u0442\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0443.';
    const txt = $("#subGateText");
    if (txt) txt.textContent = '\u0414\u043b\u044f \u0434\u043e\u0441\u0442\u0443\u043f\u0430 \u043a \u0431\u0435\u0441\u043f\u043b\u0430\u0442\u043d\u043e\u043c\u0443 \u0441\u0435\u0440\u0432\u0438\u0441\u0443 \u043f\u043e\u0434\u043f\u0438\u0448\u0438\u0442\u0435\u0441\u044c \u043d\u0430 \u043a\u0430\u043d\u0430\u043b \u0438 \u0447\u0430\u0442, \u0437\u0430\u0442\u0435\u043c \u043d\u0430\u0436\u043c\u0438\u0442\u0435 \u00ab\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043f\u043e\u0434\u043f\u0438\u0441\u043a\u0443\u00bb.';
    const access = $("#accessBlock"); if (access && required) access.style.display = 'none';
    const noAccess = $("#noAccessBlock"); if (noAccess && required) noAccess.style.display = 'none';
  }
  async function checkSubscriptionGate(force){
    try{
      const btn = $("#subGateCheckBtn");
      if (btn) { btn.disabled = true; btn.textContent = '\u041f\u0440\u043e\u0432\u0435\u0440\u044f\u0435\u043c...'; }
      const prof = await api("/api/webapp/profile", {method:"POST", body:{initData:state.initData,start_param:state.startParam,u:state.u,sig:state.sig, force_check: !!force}, timeoutMs:8000});
      if (prof && (prof.ok !== false)) {
        state.profile = { ...(state.profile||{}), ...prof };
        saveCache();
      }
      renderProfile(); renderStatus(); renderSubGate();
      const check = getSubCheck();
      if (check.ok) {
        toast('\u041f\u043e\u0434\u043f\u0438\u0441\u043a\u0430 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0430');
        const card=$("#subGateCard"); if(card) card.style.display='none';
        const access=$("#accessBlock"); if(access) access.style.display='';
        const noAccess=$("#noAccessBlock"); if(noAccess) noAccess.style.display='';
      } else {
        const missing = Array.isArray(check.missing) ? check.missing : [];
        const names = missing.map(m=>m.title||m.chat).filter(Boolean).join(', ');
        toast(names ? ('\u0415\u0449\u0451 \u043d\u0435 \u043f\u043e\u0434\u043f\u0438\u0441\u0430\u043d\u044b: ' + names) : '\u041f\u043e\u0434\u043f\u0438\u0441\u043a\u0430 \u043f\u043e\u043a\u0430 \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430');
      }
    } catch(e) {
      toast('\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043f\u043e\u0434\u043f\u0438\u0441\u043a\u0443. \u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u0435\u0449\u0451 \u0440\u0430\u0437.');
    } finally {
      const btn = $("#subGateCheckBtn");
      if (btn) { btn.disabled = false; btn.textContent = '\u2705 \u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043f\u043e\u0434\u043f\u0438\u0441\u043a\u0443'; }
    }
  }
  function localUserFallback(){
    const u = tg?.initDataUnsafe?.user || null;
    if (!u) return null;
    return { id: u.id, username: u.username || "", first_name: u.first_name || "", last_name: u.last_name || "" };
  }
  function setUserLabel(u){
    const name=[u?.first_name,u?.last_name].filter(Boolean).join(" ")||u?.username||"Пользователь";
    const uname = u?.username ? `@${u.username}` : "";
    const id = u?.id ? `ID ${u.id}` : "";
    const parts=[name, uname, id].filter(Boolean);
    $("#userLabel").textContent = parts.join(" · ") || "Откройте в Telegram";
  }
  const TG_CACHE_KEY = "tasko_boot_cache_v1";
  function tgStorageApi(){
    const wa = tg || window.Telegram?.WebApp;
    return wa?.CloudStorage || wa?.DeviceStorage || null;
  }
  function tgCloudGet(key){
    return new Promise((resolve) => {
      try {
        const api = tgStorageApi();
        if (!api || typeof api.getItem !== "function") return resolve(null);
        api.getItem(key, (err, value) => {
          if (err) return resolve(null);
          resolve(typeof value === "string" ? value : (value == null ? null : String(value)));
        });
      } catch { resolve(null); }
    });
  }
  function tgCloudSet(key, value){
    return new Promise((resolve) => {
      try {
        const api = tgStorageApi();
        if (!api || typeof api.setItem !== "function") return resolve(false);
        api.setItem(key, String(value), (err) => resolve(!err));
      } catch { resolve(false); }
    });
  }
  function applyCachedSnapshot(cached){
    if(!cached || typeof cached !== "object") return false;
    if(cached.profile && !state.profile) state.profile = cached.profile;
    if(Array.isArray(cached.plans) && !state.plans.length) state.plans = cached.plans;
    if(cached.user && !state.user) state.user = cached.user;
    if(typeof cached.subUrl === "string" && cached.subUrl && !state.subUrl) state.subUrl = cached.subUrl;
    if(typeof cached.token === "string" && cached.token && !state.token){
      state.token = cached.token;
      try { localStorage.setItem("tasko_token", state.token); } catch {}
    }
    const lic = getActiveLicense();
    if(lic?.license_key && !state.token){ state.token = lic.license_key; try { localStorage.setItem("tasko_token", state.token); } catch {} }
    return true;
  }
  function loadProfileCache(){
    try{
      const raw = localStorage.getItem("tasko_profile_cache");
      if(!raw) return;
      const cached = JSON.parse(raw);
      applyCachedSnapshot(cached);
    }catch(e){ console.warn("profile cache load failed", e); }
  }
  function saveProfileCache(){
    try{
      const lic = getActiveLicense();
      const exp = Number(lic?.expires_at || 0);
      const now = Math.floor(Date.now()/1000);
      const daysLeft = exp ? Math.max(0, Math.ceil((exp-now)/86400)) : null;
      const feedUrl = (state.token ? buildFeedUrl(state.token) : (state.subUrl || ""));
      const payload = {
        ts: Date.now(),
        profile: state.profile || null,
        plans: state.plans || [],
        user: state.user || null,
        subUrl: state.subUrl || feedUrl || "",
        token: state.token || lic?.license_key || "",
        feedUrl: feedUrl || "",
        daysLeft,
        expires_at: exp || 0,
      };
      localStorage.setItem("tasko_profile_cache", JSON.stringify(payload));
      // Hybrid async mirror to Telegram CloudStorage/DeviceStorage for instant boot on next open.
      tgCloudSet(TG_CACHE_KEY, JSON.stringify(payload)).catch(()=>{});
    }catch(e){ /* ignore quota/private mode */ }
  }
  async function hydrateProfileCacheFromTelegram(){
    try{
      const raw = await tgCloudGet(TG_CACHE_KEY);
      if(!raw) return false;
      const cached = JSON.parse(raw);
      if(!cached || typeof cached !== "object") return false;
      // Only hydrate when local state is empty/stale.
      const hadProfile = !!state.profile;
      applyCachedSnapshot(cached);
      if(!hadProfile && state.profile){
        try { localStorage.setItem("tasko_profile_cache", JSON.stringify(cached)); } catch {}
        return true;
      }
      return false;
    }catch{ return false; }
  }
  async function loadProfile(){
    const local = localUserFallback();
    if (local) { state.user = state.user || local; setUserLabel(state.user || local); }
    const hasSigned = !!(state.u && state.sig);
    if(!state.initData && !hasSigned){
      if (local) { setUserLabel(local); } else { $("#userLabel").textContent="Откройте в Telegram"; }
      renderStatus(); renderPlans(); await updateConnectUI(); renderReferral(); renderProfile(); renderSubGate();
      return;
    }
    try {
      if (state.initData) {
        const auth=await api("/api/webapp/auth",{method:"POST",body:{initData:state.initData,u:state.u,sig:state.sig},timeoutMs:4000}).catch(()=>null);
        if (auth?.user) { state.user=auth.user || local || state.user; setUserLabel(state.user); }
      }
      const prof=await api("/api/webapp/profile",{method:"POST",body:{initData:state.initData,start_param:state.startParam,u:state.u,sig:state.sig},timeoutMs:6000});
      state.profile=prof;
      if (prof?.direct_vless_link) state.directVlessLink = String(prof.direct_vless_link || "");
      if (prof?.user) { state.user = prof.user; setUserLabel(state.user); }
      state.plans=prof.plans||state.plans||[];
      const lic=getActiveLicense();
      if(lic?.license_key){ state.token=lic.license_key; localStorage.setItem("tasko_token",state.token); }
      const sub = String(prof?.sub_url || prof?.active_license?.cdn_url || prof?.active_license?.reserve_url || "").trim();
      if (sub) state.subUrl = sub;
      if (prof?.referral) state.referral = { ...state.referral, ...prof.referral };
      if (typeof prof?.referrals_count === "number") state.referral.invited = Math.max(Number(state.referral.invited||0), prof.referrals_count);
      saveProfileCache();
    } catch(e) {
      if (local) { state.user = state.user || local; setUserLabel(state.user || local); }
      console.warn("profile load failed", e);
      // keep local/cache fallback visible; server data unavailable
    }
    renderStatus(); renderPlans(); await updateConnectUI(); renderReferral(); renderProfile(); renderSubGate();
  }
  async function activateTrial(){
    const btn=$("#trialBtn") || $("#trialBtnInline");
    const hint=$("#trialHint");
    if(btn) btn.disabled=true;
    if(hint) hint.textContent="Активация...";
    try{
      const res=await api("/api/trial",{method:"POST",body:{device_id:getDeviceId(),device:state.device}});
      const token = res?.token || res?.licenseKey || res?.license?.key || "";
      if(token){
        state.token=token;
        localStorage.setItem("tasko_token",token);
      }
      if(hint) hint.textContent="Пробный период активирован. Ссылка подписки готова.";
      toast("Пробный период активирован");
      if(state.initData){ try{ await loadProfile(); }catch{} }
      await updateConnectUI();
      renderStatus();
      gateAccessUI();
    } catch(e){
      const msg=e?.data?.message||e?.data?.error||e?.message||"Не удалось активировать пробный период.";
      if(hint) hint.textContent=msg;
      toast(msg);
    } finally{ if(btn) btn.disabled=false; }
  }
  function openBotFallback(url){
    const u = url || "https://t.me/taskovpnbot";
    try {
      if (tg?.openTelegramLink) { tg.openTelegramLink(u); return; }
      if (tg?.openLink) { tg.openLink(u); return; }
    } catch {}
    window.open(u, "_blank");
  }

  function showPayModal({ title, status, url, qrData }) {
    const modal = $("#payModal");
    const statusEl = $("#payModalStatus");
    const hintEl = $("#payModalHint");
    const qrWrap = $("#payQrWrap");
    const qrEl = $("#payQr");
    const linkEl = $("#payOpenLink");
    if ($("#payModalTitle")) $("#payModalTitle").textContent = title || "Оплата";
    if (statusEl) statusEl.textContent = status || "Подготовка платежа…";
    if (hintEl) hintEl.textContent = "После оплаты доступ активируется автоматически.";
    if (qrEl) qrEl.innerHTML = "";
    if (qrWrap) qrWrap.classList.add("hidden");
    if (linkEl) { linkEl.style.display = "none"; linkEl.classList.add("hidden"); linkEl.href = "#"; }

    const qrValue = String(qrData || url || "").trim();
    if (qrValue && qrEl && qrWrap) {
      try {
        if (window.QRCode) {
          // qrcode.min.js API variants: new QRCode(el, text) or QRCode.toCanvas
          if (typeof window.QRCode.toCanvas === "function") {
            const canvas = document.createElement("canvas");
            qrEl.appendChild(canvas);
            window.QRCode.toCanvas(canvas, qrValue, { width: 220, margin: 1 });
          } else {
            new window.QRCode(qrEl, { text: qrValue, width: 220, height: 220, correctLevel: window.QRCode.CorrectLevel?.M });
          }
          qrWrap.classList.remove("hidden");
        }
      } catch {}
    }

    if (url && linkEl) {
      linkEl.href = url;
      linkEl.style.display = "block";
      linkEl.classList.remove("hidden");
    }
    if (modal) { modal.classList.remove("hidden"); modal.setAttribute("aria-hidden", "false"); }
  }

  function hidePayModal() {
    const modal = $("#payModal");
    if (modal) { modal.classList.add("hidden"); modal.setAttribute("aria-hidden", "true"); }
  }

  function openCryptoModal(planId) {
    state.cryptoPlanId = String(planId || "");
    const plan = (state.plans||[]).find(p=>String(p.id)===String(planId));
    const sub = $("#cryptoModalSub");
    if (sub) sub.textContent = plan ? ("Тариф: " + plan.title + " • " + (plan.price_rub || 0) + " ₽") : "Выберите крипто-провайдер";
    const modal = $("#cryptoModal");
    if (modal) { modal.classList.remove("hidden"); modal.setAttribute("aria-hidden", "false"); }
  }
  function hideCryptoModal() {
    const modal = $("#cryptoModal");
    if (modal) { modal.classList.add("hidden"); modal.setAttribute("aria-hidden", "true"); }
  }

  function openCardModal(planId) {
    state.cardPlanId = String(planId || "");
    const plan = (state.plans||[]).find(p=>String(p.id)===String(planId));
    const sub = $("#cardModalSub");
    if (sub) sub.textContent = plan ? ("Тариф: " + plan.title + " • " + (plan.price_rub || 0) + " ₽") : "Выберите способ оплаты";
    const modal = $("#cardModal");
    if (modal) { modal.classList.remove("hidden"); modal.setAttribute("aria-hidden", "false"); }
  }
  function hideCardModal() {
    const modal = $("#cardModal");
    if (modal) { modal.classList.add("hidden"); modal.setAttribute("aria-hidden", "true"); }
  }

  async function buy(planId, method, subProvider){
    const m = String(method || "").trim().toLowerCase();
    const sp = String(subProvider || "").trim().toLowerCase();
    if(!state.initData){
      openBotFallback(`https://t.me/taskovpnbot?start=buy_${encodeURIComponent(planId)}`);
      return;
    }
    try{
      showPayModal({ title: "Оплата", status: "Создаём платёж…", url: "", qrData: "" });
      const tgId = String(tg?.initDataUnsafe?.user?.id || state.user?.id || state.profile?.user?.id || "");
      const payload = { initData: state.initData, plan_id: planId, method: m, user_id: tgId, u: state.u, sig: state.sig };
      if (sp && (m === "crypto" || m === "card" || m === "sbp")) payload.sub_provider = sp;
      const res = await api("/api/pay/create", {
        method: "POST",
        body: payload
      });

      if (!res?.ok) {
        hidePayModal();
        const reason = String(res?.detail || res?.error || "").trim();
        const safeReason = reason ? reason.slice(0, 160) : "неизвестная ошибка";
        const fallback = res?.fallback_bot_url || `https://t.me/taskovpnbot?start=buy_${encodeURIComponent(planId)}`;
        toast(`Не удалось создать платёж: ${safeReason}`);
        openBotFallback(fallback);
        return;
      }

      const url = String(res.payment_url || res.invoice_link || "").trim();
      const qrData = String(res.qr_data || "").trim();

      if (m === "stars" && url) {
        hidePayModal();
        if (tg?.openInvoice) {
          tg.openInvoice(url, (status) => {
            if (status === "paid") { toast("Оплата прошла"); loadProfile().catch(() => {}); }
            else if (status === "cancelled") { toast("Оплата отменена"); }
          });
        } else {
          window.open(url, "_blank");
        }
        return;
      }

      // For SBP/card/crypto: show QR + payment button in modal
      showPayModal({
        title: "Оплата",
        status: qrData ? "Отсканируйте QR-код или нажмите кнопку ниже." : "Нажмите кнопку ниже, чтобы перейти к оплате.",
        url,
        qrData,
      });

      // Also open payment link for non-QR flows (card/crypto) to reduce friction
      if (url && !qrData && (m === "card" || m === "crypto")) {
        try { if (tg?.openLink) tg.openLink(url); else window.open(url, "_blank"); } catch {}
      }
      return;
    } catch(e){
      hidePayModal();
      const d=e?.data||{};
      const fallback = d.fallback_bot_url || `https://t.me/taskovpnbot?start=buy_${encodeURIComponent(planId)}`;
      openBotFallback(fallback);
      return;
    }
  }
  const DOCS = {
    rules: { title:"Правила", html:`<p>Сервис предоставляется как есть. Не передавайте ключи третьим лицам. Возврат по запросу в поддержку.</p>` }
  };
  function openDoc(key){
    const doc = DOCS.rules;
    $("#docModalTitle").textContent = doc.title;
    $("#docModalBody").innerHTML = doc.html;
    const m = $("#docModal");
    m.classList.remove("hidden");
    m.setAttribute("aria-hidden", "false");
  }
  function closeDoc(){ const m=$("#docModal"); if(!m) return; m.classList.add("hidden"); m.setAttribute("aria-hidden","true"); }

  function detectClientOs(){
    const ua = String(navigator.userAgent || "");
    const p = String(tg?.platform || "").toLowerCase();
    if (p === "ios" || /iPad|iPhone|iPod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)) return "ios";
    if (p === "android" || /android/i.test(ua)) return "android";
    return "other";
  }
  function applyDeviceRecommendation(){
    const os = detectClientOs();
    const hint = $("#deviceHint");
    const iosRow = $("#installIosRow");
    const androidRow = $("#installAndroidRow");
    [iosRow, androidRow].forEach((el)=>{ if(el) el.classList.remove("recommended"); });
    if (os === "ios") {
      if (iosRow) iosRow.classList.add("recommended");
      if (hint) hint.textContent = "Ваше устройство: iPhone/iPad — рекомендуем установить INCY.";
    } else if (os === "android") {
      if (androidRow) androidRow.classList.add("recommended");
      if (hint) hint.textContent = "Ваше устройство: Android — рекомендуем установить TASKO VPN (APK).";
    } else {
      if (hint) hint.textContent = "Выберите клиент под ваше устройство: Android — TASKO VPN, iPhone/iPad — INCY.";
    }
  }

  function bindUI(){
    applyDeviceRecommendation();
    $$(".tab").forEach(b=>b.addEventListener("click",()=>{ hapticImpact("light"); setScreen(b.dataset.screen); }));
    $$(".seg").forEach(b=>b.addEventListener("click",()=>{ $$(".seg").forEach(x=>x.classList.remove("active")); b.classList.add("active"); state.device=b.dataset.device; if(state.token||getActiveLicense()?.license_key) updateConnectUI(); }));
    $("#refreshBtn").addEventListener("click", async ()=>{ toast("Обновляю..."); try{ await loadProfile(); }catch{ toast("Не удалось обновить"); } });

    const subGateCheckBtn = $("#subGateCheckBtn");
    if (subGateCheckBtn) subGateCheckBtn.addEventListener("click", ()=>{ checkSubscriptionGate(true).catch(()=>{}); });
    $("#connectBtn").addEventListener("click", async ()=>{
      hapticImpact("light");
      if(!state.subUrl){ setScreen("plans"); toast("Сначала оформите доступ"); return; }
      try { await navigator.clipboard.writeText(state.subUrl); hapticNotify("success"); } catch {
        try { const ta=document.createElement('textarea'); ta.value=state.subUrl; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); hapticNotify("success"); } catch {}
      }
      const ua = String(navigator.userAgent || "");
      const tgPlatform = String(tg?.platform || "").toLowerCase();
      const isAndroid = tgPlatform === "android" || /android/i.test(ua);
      const os = isAndroid ? "android" : "ios";
      const token = String(state.token || getActiveLicense()?.license_key || "").trim();
      const subParam = token || state.subUrl;
      const connectUrl = `https://tasko.alwaysdata.net/connect?sub=${encodeURIComponent(subParam)}&os=${encodeURIComponent(os)}`;
      try {
        if (tg?.openLink) { tg.openLink(connectUrl); }
        else { window.open(connectUrl, "_blank", "noopener"); }
      } catch {
        window.location.href = connectUrl;
      }
      toast("Ссылка скопирована. Открываю подключение…");
    });
    $("#copyBtn").addEventListener("click", async ()=>{ hapticImpact("light"); if(!state.subUrl) return; try{ await navigator.clipboard.writeText(state.subUrl); hapticNotify("success"); toast("Ссылка скопирована"); }catch{ const ta=document.createElement('textarea'); ta.value=state.subUrl; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); hapticNotify("success"); toast("Ссылка скопирована"); } });

    const bindImport = (id, kind) => { const b=$(id); if(b) b.addEventListener("click", ()=>{ hapticImpact("light"); oneClickImport(kind); }); };
    bindImport("#importIncyBtn","incy");
    bindImport("#importV2rayBtn","v2ray");
    bindImport("#importHpBtn","hp");
    const copyReserveBtn=$("#copyReserveBtn"); if(copyReserveBtn) copyReserveBtn.addEventListener("click", async ()=>{ const v=String(state.reserveSubUrl||"").trim(); if(!v) return; try{ await navigator.clipboard.writeText(v); toast("Резервная ссылка скопирована"); }catch{ const ta=document.createElement('textarea'); ta.value=v; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); toast("Резервная ссылка скопирована"); } });
    const copyIdBtn=$("#copyIdBtn"); if(copyIdBtn) copyIdBtn.addEventListener("click", async ()=>{ const id=String(tg?.initDataUnsafe?.user?.id || state.user?.id || state.profile?.user?.id || ""); if(!id){ toast("ID недоступен"); return; } try{ await navigator.clipboard.writeText(id); toast("ID скопирован"); }catch{ const ta=document.createElement('textarea'); ta.value=id; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); toast("ID скопирован"); } });
    const trialBtnEl=$("#trialBtn"); if(trialBtnEl) trialBtnEl.addEventListener("click", activateTrial);
    const trialInline=$("#trialBtnInline"); if(trialInline) trialInline.addEventListener("click", activateTrial);
    const choosePlanBtn=$("#choosePlanBtn"); if(choosePlanBtn) choosePlanBtn.addEventListener("click", ()=>setScreen("plans"));
    const buyBtnInline=$("#buyBtnInline"); if(buyBtnInline) buyBtnInline.addEventListener("click", ()=>setScreen("plans"));
    $("#plansList").addEventListener("click", (e)=>{
      const trialBtn=e.target.closest("[data-trial-plan]");
      if(trialBtn){ activateTrial(); return; }
      const btn=e.target.closest("[data-buy]"); if(!btn) return;
      const method = String(btn.dataset.buy || "");
      const planId = String(btn.dataset.plan || "");
      if (method === "crypto") { openCryptoModal(planId); return; }
      if (method === "card" || method === "sbp") { openCardModal(planId); return; }
      buy(planId, method);
    });
    $("#copyRefBtn").addEventListener("click", async ()=>{ const link=$("#refLink").textContent; if(!link||link.startsWith("Откройте")) return; try{ await navigator.clipboard.writeText(link); toast("Ссылка скопирована"); }catch{ toast("Не удалось скопировать"); } });
    $("#shareRefBtn").addEventListener("click", ()=>{ const link=$("#refLink").textContent; if(!link||link.startsWith("Откройте")) return; const shareText="TASKO VPN — быстрый доступ к сети. Подключайся по моей ссылке и получи бонусные дни"; const wa=tg||window.Telegram?.WebApp; const url=`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(shareText)}`; try{ if(wa?.openTelegramLink){ wa.openTelegramLink(url); toast("Выберите чат для отправки"); return; } }catch{} try{ if(wa?.switchInlineQuery){ wa.switchInlineQuery(`${shareText}: ${link}`, true); toast("Выберите чат для отправки"); return; } }catch{} window.open(url,"_blank"); });
    $$(".doc-btn").forEach(b=>b.addEventListener("click",()=>openDoc(b.dataset.doc)));
    $("#docModalClose").addEventListener("click", closeDoc);
    $("#docModal").addEventListener("click", (e)=>{ if(e.target.id==="docModal") closeDoc(); });
    const aiOpen=$("#aiOpenBtn"); if(aiOpen) aiOpen.addEventListener("click", openAiModal);
    const aiClose=$("#aiModalClose"); if(aiClose) aiClose.addEventListener("click", closeAiModal);
    const aiModal=$("#aiModal"); if(aiModal) aiModal.addEventListener("click", (e)=>{ if(e.target.id==="aiModal") closeAiModal(); });
    const aiSend=$("#aiSendBtn"); if(aiSend) aiSend.addEventListener("click", sendAiQuestion);
    const aiInput=$("#aiInput"); if(aiInput) aiInput.addEventListener("keydown", (e)=>{ if(e.key==="Enter"){ e.preventDefault(); sendAiQuestion(); } });
    const payClose=$("#payModalClose"); if(payClose) payClose.addEventListener("click", hidePayModal);
    const payModal=$("#payModal"); if(payModal) payModal.addEventListener("click", (e)=>{ if(e.target.id==="payModal") hidePayModal(); });
    const cardClose=$("#cardModalClose"); if(cardClose) cardClose.addEventListener("click", hideCardModal);
    const cardModal=$("#cardModal"); if(cardModal) cardModal.addEventListener("click", (e)=>{ if(e.target.id==="cardModal") hideCardModal(); });
    const cardBtns = $("#cardProviderButtons");
    if (cardBtns) cardBtns.querySelectorAll("[data-card-provider]").forEach(b=>b.addEventListener("click", ()=>{
      const provider = String(b.dataset.cardProvider || "").trim();
      const planId = String(state.cardPlanId || "");
      hideCardModal();
      if (!planId || !provider) return;
      buy(planId, "card", provider);
    }));
    const cryptoClose=$("#cryptoModalClose"); if(cryptoClose) cryptoClose.addEventListener("click", hideCryptoModal);
    const cryptoModal=$("#cryptoModal"); if(cryptoModal) cryptoModal.addEventListener("click", (e)=>{ if(e.target.id==="cryptoModal") hideCryptoModal(); });
    const cryptoBtns = $("#cryptoProviderButtons");
    if (cryptoBtns) cryptoBtns.querySelectorAll("[data-crypto-provider]").forEach(b=>b.addEventListener("click", ()=>{
      const provider = String(b.dataset.cryptoProvider || "").trim();
      const planId = String(state.cryptoPlanId || "");
      hideCryptoModal();
      if (!planId || !provider) return;
      buy(planId, "crypto", provider);
    }));
    const qkBtn=$("#quickKeyBtn"); if(qkBtn) qkBtn.addEventListener("click", async ()=>{
      const out=$("#quickKeyValue"); const copy=$("#quickKeyCopyBtn"); const hint=$("#quickKeyHint"); const actions=$("#quickKeyActions");
      qkBtn.disabled=true; const prev=qkBtn.textContent; qkBtn.textContent="Копируем...";
      try {
        let key = String(state.directVlessLink || state.quickKey || "").trim();
        if (!key) {
          const res=await api("/api/quick-key");
          key = String(res?.direct_vless_link || res?.key || "").trim();
          if (res?.direct_vless_link) state.directVlessLink = String(res.direct_vless_link);
        }
        if(key){
          state.quickKey=key;
          if(out){ out.style.display="block"; out.value=key; try{ out.focus(); out.select(); }catch(e){} }
          if(hint) hint.style.display="block";
          if(actions) actions.style.display="flex";
          if(copy) copy.disabled=false;
          try{ await navigator.clipboard.writeText(key); toast("Быстрый ключ скопирован. Вставьте его в INCY/TASKO VPN."); }
          catch{
            try{
              if(out){ out.focus(); out.select(); }
              const ok = document.execCommand && document.execCommand('copy');
              if(ok){ toast("Быстрый ключ скопирован"); }
              else { toast("Ключ получен — выделите и скопируйте вручную"); }
            }catch{ toast("Ключ получен — выделите и скопируйте вручную"); }
          }
        } else {
          toast("Не удалось получить ключ");
        }
      } catch(e){
        toast("Ошибка получения ключа");
      } finally {
        qkBtn.disabled=false; qkBtn.textContent=prev || "📋 Скопировать быстрый ключ (если подписка не грузится)";
      }
    });
    const qkCopy=$("#quickKeyCopyBtn"); if(qkCopy) qkCopy.addEventListener("click", async ()=>{
      const out=$("#quickKeyValue");
      const key=state.quickKey || (out && out.value) || "";
      if(!key){ toast("Сначала получите ключ"); return; }
      try{ await navigator.clipboard.writeText(key); toast("Ключ скопирован"); }
      catch{
        try{
          if(out){ out.style.display="block"; out.value=key; out.focus(); out.select(); }
          const ok = document.execCommand && document.execCommand('copy');
          if(ok){ toast("Ключ скопирован"); }
          else { toast("Выделите ключ и скопируйте вручную"); }
        }catch{ toast("Выделите ключ и скопируйте вручную"); }
      }
    });
    const tasksClose=$("#tasksModalClose"); if(tasksClose) tasksClose.addEventListener("click", closeTasksModal);
    const tasksModal=$("#tasksModal"); if(tasksModal) tasksModal.addEventListener("click", (e)=>{ if(e.target.id==="tasksModal") closeTasksModal(); });
    const tasksOpen=$("#tasksOpenBtn") || $("#openTasksBtn"); if(tasksOpen) tasksOpen.addEventListener("click", openTasksModal);
    const tasksOpenRef=$("#openTasksBtnRef"); if(tasksOpenRef) tasksOpenRef.addEventListener("click", openTasksModal);
    const autoRefreshTasks = async () => {
      const modal = $("#tasksModal");
      if (!modal || modal.classList.contains("hidden")) return;
      try { await loadTasks(); } catch {}
    };
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { autoRefreshTasks(); } });
    try { tg?.onEvent?.("activated", () => { autoRefreshTasks(); }); } catch {}
    const payoutBtn=$("#payoutBtn"); if(payoutBtn) payoutBtn.addEventListener("click", requestPayout);
    $$("#payoutMethods [data-payout-method]").forEach(b=>b.addEventListener("click", ()=>{
      $$("#payoutMethods [data-payout-method]").forEach(x=>x.classList.remove("selected"));
      b.classList.add("selected");
      state.payoutMethod = b.dataset.payoutMethod || "card";
    }));
  }
  async function openTasksModal(){
    const modal=$("#tasksModal"); const body=$("#tasksModalBody");
    if(!modal||!body) return;
    modal.classList.remove("hidden"); modal.setAttribute("aria-hidden","false");
    await loadTasks();
  }

  function taskPendingKey(taskId){ return `tasko_task_pending:${String(taskId||"")}`; }
  function setTaskPending(taskId){ try{ localStorage.setItem(taskPendingKey(taskId), String(Date.now())); }catch{} }
  function clearTaskPending(taskId){ try{ localStorage.removeItem(taskPendingKey(taskId)); }catch{} }
  function isTaskPending(taskId){
    try{
      const v = Number(localStorage.getItem(taskPendingKey(taskId)) || 0);
      if(!v) return false;
      if((Date.now() - v) > 24*60*60*1000){ localStorage.removeItem(taskPendingKey(taskId)); return false; }
      return true;
    }catch{ return false; }
  }
  function applyTaskPendingUi(root){
    if(!root) return;
    root.querySelectorAll("[data-task-row]").forEach((row)=>{
      const id = String(row.getAttribute("data-task-row") || "");
      const status = row.querySelector("[data-task-status]");
      const checkBtn = row.querySelector("[data-task-check]");
      if (isTaskPending(id)) {
        row.classList.add("is-pending");
        if (status) status.textContent = "Ожидает проверки — нажмите «Проверить»";
        if (checkBtn) { checkBtn.textContent = "Проверить"; }
      } else {
        row.classList.remove("is-pending");
        if (status) status.textContent = "";
      }
    });
  }
  function hapticImpact(style="light"){ try{ tg?.HapticFeedback?.impactOccurred?.(style); }catch{} }
  function hapticNotify(type="success"){ try{ tg?.HapticFeedback?.notificationOccurred?.(type); }catch{} }

  async function loadTasks(){
    const body=$("#tasksModalBody"); if(!body) return;
    const prevScroll = body.scrollTop || 0;
    const hadList = !!body.querySelector(".task-list");
    if (!hadList) body.innerHTML='<div class="muted">Загружаем задания...</div>';
    try{
      const tgId = String(tg?.initDataUnsafe?.user?.id || state.user?.id || state.profile?.user?.id || "");
      const res = await api("/api/webapp/tasks", {method:"POST", body:{initData: state.initData, tg_id: tgId, u: state.u, sig: state.sig}, timeoutMs: 8000});
      const tasks = Array.isArray(res?.tasks)?res.tasks:[];
      state.claimedTaskIds = Array.isArray(res?.claimed_task_ids) ? res.claimed_task_ids.map(String) : [];
      if(!tasks.length){
        body.innerHTML='<div class="muted">Сейчас новых заданий нет. Подписанные каналы скрыты. Попробуйте позже.</div>';
        return;
      }
      body.innerHTML = '<div class="task-list">' + tasks.map(t=>{
        const rawId = String(t.id||"");
        const id=escapeHtml(rawId); const prov=escapeHtml(String(t.provider||"manual"));
        const title=escapeHtml(String(t.title||"Задание")); const desc=escapeHtml(String(t.description||""));
        const url=String(t.action_url||"");
        const reward=Number(t.reward_days||2);
        const pending = isTaskPending(rawId);
        const statusText = pending ? "Ожидает проверки — нажмите «Проверить»" : "";
        const openBtn = url ? `<button class="task-btn" data-task-open="${escapeHtml(url)}" data-task-id="${id}">Подписаться</button>` : "";
        const checkLabel = pending ? "Проверить" : "Проверить и забрать дни";
        return `<div class="task-item ${pending ? "is-pending" : ""}" data-task-row="${id}"><div style="min-width:0;flex:1"><div class="task-title">${title}</div><div class="task-desc">${desc}</div><div class="task-status" data-task-status>${escapeHtml(statusText)}</div><div class="task-actions">${openBtn}<button class="task-btn primary" data-task-check="${id}" data-task-provider="${prov}">${checkLabel}</button></div></div><div class="task-reward">+${reward} дн.</div></div>`;
      }).join("") + '</div>';
      body.querySelectorAll("[data-task-open]").forEach(btn=>btn.addEventListener("click", ()=>{
        const url = String(btn.dataset.taskOpen || "");
        const taskId = String(btn.dataset.taskId || "");
        if (!url) return;
        hapticImpact("light");
        if (taskId) {
          setTaskPending(taskId);
          const row = body.querySelector(`[data-task-row="${CSS.escape(taskId)}"]`);
          if (row) {
            row.classList.add("is-pending");
            const st = row.querySelector("[data-task-status]"); if (st) st.textContent = "Ожидает проверки — нажмите «Проверить»";
            const cb = row.querySelector("[data-task-check]"); if (cb) cb.textContent = "Проверить";
          }
        }
        try { if (tg?.openTelegramLink && /^https?:\/\/t\.me\//i.test(url)) { tg.openTelegramLink(url); return; } } catch {}
        window.open(url, "_blank", "noopener");
      }));
      body.querySelectorAll("[data-task-check]").forEach(btn=>btn.addEventListener("click", ()=>checkTask(btn.dataset.taskProvider, btn.dataset.taskCheck, btn)));
      applyTaskPendingUi(body);
      if (hadList) body.scrollTop = prevScroll;
    }catch(e){
      if (!hadList) body.innerHTML='<div class="muted">Не удалось загрузить задания. Попробуйте ещё раз или откройте бота @taskovpnbot.</div>';
    }
  }
  function closeTasksModal(){ const m=$("#tasksModal"); if(!m) return; m.classList.add("hidden"); m.setAttribute("aria-hidden","true"); }

  function openAiModal(){
    const m=$("#aiModal"); if(!m) return;
    m.classList.remove("hidden"); m.setAttribute("aria-hidden","false");
    setTimeout(()=>{ try{ $("#aiInput")?.focus(); }catch{} }, 50);
  }
  function closeAiModal(){ const m=$("#aiModal"); if(!m) return; m.classList.add("hidden"); m.setAttribute("aria-hidden","true"); }
  function appendAiMsg(role, text){
    const log=$("#aiChatLog"); if(!log) return;
    const div=document.createElement("div");
    div.className = "ai-msg " + (role==="user" ? "ai-msg-user" : "ai-msg-bot");
    div.textContent = String(text||"");
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }
  async function sendAiQuestion(){
    const input=$("#aiInput"); const btn=$("#aiSendBtn"); const hint=$("#aiHint");
    const q = String(input?.value||"").trim();
    if(!q) return;
    appendAiMsg("user", q);
    input.value="";
    if(btn) btn.disabled=true;
    if(hint) hint.textContent="Думаю над ответом...";
    try{
      const tgId = String(tg?.initDataUnsafe?.user?.id || state.user?.id || state.profile?.user?.id || "");
      const res = await api("/api/ai/ask", {method:"POST", body:{ initData: state.initData||"", message:q, question:q, tg_id:tgId, context:"webapp" }});
      const answer = String(res?.answer || res?.error || "Не удалось получить ответ. Попробуйте позже.");
      appendAiMsg("bot", answer);
      if(hint) hint.textContent = res?.ok ? "Ответы носят справочный характер. По возвратам и сложным сбоям — @shakhsinovvv." : "Если вопрос срочный, напишите @shakhsinovvv.";
    }catch(e){
      appendAiMsg("bot", "Не удалось связаться с помощником. Попробуйте позже или напишите @shakhsinovvv.");
      if(hint) hint.textContent="Ошибка соединения.";
    }finally{
      if(btn) btn.disabled=false;
      try{ input?.focus(); }catch{}
    }
  }
  async function checkTask(provider, taskId, btn){
    if(!state.initData && !(state.u && state.sig)){ toast("Откройте mini app из Telegram"); return; }
    hapticImpact("light");
    const old=btn.textContent; btn.disabled=true; btn.textContent="Проверяем...";
    try{
      const tgId = String(tg?.initDataUnsafe?.user?.id || state.user?.id || state.profile?.user?.id || "");
      const res = await api("/api/webapp/tasks/check", {method:"POST", body:{initData:state.initData, provider, task_id:taskId, tg_id: tgId, u: state.u, sig: state.sig}, timeoutMs: 8000});
      if(res.ok){
        const days = Number(res.days_added||0);
        const msg = res.already_claimed ? (res.message || "Уже начислено") : (days ? `Начислено +${days} дн.` : "Готово");
        clearTaskPending(String(taskId||""));
        hapticNotify("success");
        toast(msg);
        btn.textContent = res.already_claimed ? "Уже получено" : "Получено";
        try{ await loadProfile(); }catch{}
        try{ await loadTasks(); }catch{}
      } else {
        if (Array.isArray(res.sponsors) && res.sponsors.length) {
          renderSubgramSponsors(res.sponsors, res.message || "Подпишитесь на каналы и вернитесь для проверки.");
        } else {
          toast(res.message||"Задание ещё не выполнено");
        }
        btn.disabled=false; btn.textContent=old;
        applyTaskPendingUi($("#tasksModalBody"));
      }
    }catch(e){
      const d = e?.data;
      if (d && Array.isArray(d.sponsors) && d.sponsors.length) renderSubgramSponsors(d.sponsors, d.message || "Подпишитесь на каналы и вернитесь для проверки.");
      toast(d?.message||"Ошибка проверки");
      btn.disabled=false; btn.textContent=old;
      applyTaskPendingUi($("#tasksModalBody"));
    }
  }

  function renderSubgramSponsors(sponsors, message){
    const body=$("#tasksModalBody"); if(!body) return;
    const prevScroll = body.scrollTop || 0;
    const items = (sponsors||[]).filter(s=>s && s.link).slice(0, 10);
    if(!items.length) return;
    const safeMsg = escapeHtml(String(message||"Подпишитесь на каналы и вернитесь для проверки."));
    body.innerHTML = `<div class="muted" style="margin-bottom:10px;">${safeMsg}</div><div class="task-list">` + items.map(s=>{
      const url = String(s.link||"");
      const txt = escapeHtml(String(s.button_text||"Подписаться"));
      const rawId = String(s.id||"subgram:check");
      const id = escapeHtml(rawId);
      const pending = isTaskPending(rawId);
      const statusText = pending ? "Ожидает проверки — нажмите «Проверить»" : "Подпишитесь и нажмите проверку.";
      const checkLabel = pending ? "Проверить" : "Проверить и забрать дни";
      return `<div class="task-item ${pending ? "is-pending" : ""}" data-task-row="${id}"><div style="min-width:0;flex:1"><div class="task-title">Спонсорский канал</div><div class="task-desc">Подпишитесь и нажмите проверку.</div><div class="task-status" data-task-status>${escapeHtml(statusText)}</div><div class="task-actions"><button class="task-btn" data-task-open="${escapeHtml(url)}" data-task-id="${id}">${txt}</button><button class="task-btn primary" data-task-check="${id}" data-task-provider="subgram">${checkLabel}</button></div></div><div class="task-reward">+2 дн.</div></div>`;
    }).join("") + `</div>`;
    body.querySelectorAll("[data-task-open]").forEach(btn=>btn.addEventListener("click", ()=>{
      const url = String(btn.dataset.taskOpen || ""); if(!url) return;
      const taskId = String(btn.dataset.taskId || "");
      hapticImpact("light");
      if (taskId) {
        setTaskPending(taskId);
        const row = body.querySelector(`[data-task-row="${CSS.escape(taskId)}"]`);
        if (row) {
          row.classList.add("is-pending");
          const st = row.querySelector("[data-task-status]"); if (st) st.textContent = "Ожидает проверки — нажмите «Проверить»";
          const cb = row.querySelector("[data-task-check]"); if (cb) cb.textContent = "Проверить";
        }
      }
      try { if (tg?.openTelegramLink && /^https?:\/\/t\.me\//i.test(url)) { tg.openTelegramLink(url); return; } } catch {}
      window.open(url, "_blank", "noopener");
    }));
    body.querySelectorAll('[data-task-check]').forEach(b=>b.addEventListener('click', ()=>checkTask(String(b.dataset.taskProvider||'subgram'), String(b.dataset.taskCheck||'subgram:check'), b)));
    body.scrollTop = prevScroll;
  }




  async function requestPayout(){
    if(!state.initData){ toast("Откройте мини-приложение в Telegram"); return; }
    const requisites = String($("#payoutRequisites")?.value||"").trim();
    if(requisites.length < 4){ toast("Укажите реквизиты"); return; }
    const btn=$("#payoutBtn"); const old=btn.textContent; btn.disabled=true; btn.textContent="Отправка...";
    try{
      const res = await api("/api/webapp/payout", {method:"POST", body:{initData:state.initData, method: state.payoutMethod||"card", requisites}});
      if(res.ok){ toast("Заявка на вывод создана"); $("#payoutRequisites").value=""; try{ await loadProfile(); }catch{} }
      else toast(res.message||"Не удалось создать заявку");
    }catch(e){ toast(e.data?.message||e.data?.error||"Ошибка вывода"); }
    finally{ btn.disabled=false; btn.textContent=old; }
  }

  function hasActiveAccess(){
    try{
      const lic=getActiveLicense();
      if(!lic) return false;
      const exp=Number(lic.expires_at||0);
      const now=Math.floor(Date.now()/1000);
      return !exp || exp>now;
    }catch(_){ return false; }
  }
    function gateAccessUI(){
    const ok=hasActiveAccess();
    const lic=getActiveLicense();
    const now=Math.floor(Date.now()/1000);
    const hadLicense = !!(lic && lic.license_key);
    const expired = hadLicense && !ok;
    const neverHad = !hadLicense;

    const no=document.getElementById('noAccessBlock');
    const yes=document.getElementById('accessBlock');
    if(no) no.hidden=!!ok;
    if(yes) yes.hidden=!ok;

    const trialBtnInline=document.getElementById('trialBtnInline');
    const buyBtnInline=document.getElementById('buyBtnInline');
    const noAccessLabel=document.getElementById('noAccessLabel');
    const noAccessText=document.getElementById('noAccessText');

    if (neverHad) {
      if (trialBtnInline) trialBtnInline.hidden = false;
      if (buyBtnInline) buyBtnInline.hidden = true;
      if (noAccessLabel) noAccessLabel.textContent = 'Доступ не активирован';
      if (noAccessText) noAccessText.textContent = 'Активируйте пробный период на 3 дня или выберите тариф — после этого здесь появится ссылка подписки для INCY.';
    } else if (expired) {
      if (trialBtnInline) trialBtnInline.hidden = true;
      if (buyBtnInline) buyBtnInline.hidden = false;
      if (noAccessLabel) noAccessLabel.textContent = 'Срок доступа истёк';
      if (noAccessText) noAccessText.textContent = 'Пробный период окончен · Оформите подписку, чтобы снова получить ссылку.';
    } else {
      if (trialBtnInline) trialBtnInline.hidden = true;
      if (buyBtnInline) buyBtnInline.hidden = true;
    }

    const devTitle=document.getElementById('deviceStatusTitle');
    const devSub=document.getElementById('deviceStatusSub');
    if(devTitle) devTitle.textContent = ok ? 'Доступ активен' : (expired ? 'Срок истёк' : 'Доступ не активирован');
    if(devSub) devSub.textContent = ok ? 'Скопируйте ссылку подписки и импортируйте её в INCY.' : (expired ? 'Оформите подписку, чтобы получить новую ссылку.' : 'Активируйте пробный период или оформите тариф.');

    const trialCard=document.getElementById('trialCard');
    if(trialCard) trialCard.hidden = !!ok;
    const sl2=document.getElementById('subLinkDevices');
    if(sl2){ sl2.textContent = ok ? (state.subUrl || sl2.textContent) : (expired ? 'Срок истёк — оформите подписку, чтобы получить ссылку.' : 'Сначала активируйте пробный период или оформите тариф.'); }

    if(!ok){
      state.subUrl="";
      const sl=document.getElementById('subLink'); if(sl) sl.textContent='Ссылка появится после активации.';
      const copyBtn=document.getElementById('copyBtn'); if(copyBtn) copyBtn.disabled=true;
    }
  }
  function getStreakState() {
    try {
      const raw = localStorage.getItem("tasko_daily_streak");
      const s = raw ? JSON.parse(raw) : {};
      return {
        count: Math.max(0, Number(s.count || 0) || 0),
        lastDate: String(s.lastDate || ""),
        best: Math.max(0, Number(s.best || 0) || 0),
      };
    } catch {
      return { count: 0, lastDate: "", best: 0 };
    }
  }

  function saveStreakState(s) {
    try { localStorage.setItem("tasko_daily_streak", JSON.stringify(s)); } catch {}
  }

  function localDateKey(d = new Date()) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function renderStreak() {
    const s = getStreakState();
    const badge = document.getElementById("streakBadge");
    const text = document.getElementById("streakText");
    if (badge) badge.textContent = `${Math.max(1, s.count || 1)} дн.`;
    if (text) {
      if (!s.lastDate) {
        text.textContent = "Отметьтесь сегодня, чтобы начать серию. Ежедневный вход помогает не пропустить бесплатные задания и продление.";
      } else {
        text.textContent = `Серия: ${s.count} дн. (лучший результат: ${Math.max(s.best, s.count)} дн.). Заходите каждый день и забирайте бесплатные дни в заданиях.`;
      }
    }
  }

  function markDailyStreak(manual = false) {
    const today = localDateKey();
    const yesterday = localDateKey(new Date(Date.now() - 86400000));
    const s = getStreakState();
    if (s.lastDate === today) {
      if (manual) { toast("Сегодня уже отмечено"); hapticNotify("success"); }
      renderStreak();
      return;
    }
    const nextCount = (s.lastDate === yesterday) ? (s.count + 1) : 1;
    const next = { count: nextCount, lastDate: today, best: Math.max(s.best || 0, nextCount) };
    saveStreakState(next);
    renderStreak();
    if (manual) { toast(`Серия: ${nextCount} дн.`); hapticNotify("success"); }
  }

  async function runPingCheck() {
    const out = document.getElementById("pingResult");
    const btn = document.getElementById("pingCheckBtn");
    if (btn) btn.disabled = true;
    if (out) out.textContent = "Проверяю доступность сервисов...";
    const targets = [
      { name: "API", url: `${API_BASE}/api/version?_=${Date.now()}` },
      { name: "Site", url: new URL("./index.html?_=" + Date.now(), window.location.href).toString() },
    ];
    const results = [];
    for (const t of targets) {
      const t0 = performance.now();
      try {
        const r = await fetch(t.url, { method: "GET", cache: "no-store" });
        const ms = Math.round(performance.now() - t0);
        results.push(`${t.name}: ${r.ok ? "OK" : "HTTP " + r.status} (${ms} ms)`);
      } catch {
        const ms = Math.round(performance.now() - t0);
        results.push(`${t.name}: ошибка (${ms} ms)`);
      }
    }
    if (out) out.textContent = results.join(" · ");
    hapticImpact("light");
    if (btn) btn.disabled = false;
  }

  function bindGrowthWidgets() {
    const streakBtn = document.getElementById("streakCheckinBtn");
    if (streakBtn) streakBtn.addEventListener("click", () => { hapticImpact("light"); markDailyStreak(true); });
    const pingBtn = document.getElementById("pingCheckBtn");
    if (pingBtn) pingBtn.addEventListener("click", () => { hapticImpact("light"); runPingCheck().catch(() => { const out = document.getElementById("pingResult"); if (out) out.textContent = "Не удалось выполнить проверку."; }); });
    markDailyStreak(false);
    renderStreak();
  }

  function init(){
    try {
      if(tg){ tg.ready(); tg.expand(); tg.setHeaderColor?.("#090D16"); tg.setBackgroundColor?.("#090D16"); }
      bindUI();
      bindGrowthWidgets();
      loadProfileCache();
      $$(".seg").forEach(b=>b.classList.toggle("active", b.dataset.device===state.device));
      // Instant local render (0ms): localStorage cache/defaults, then async Telegram CloudStorage hydrate.
      renderPlans();
      renderStatus();
      renderProfile();
      renderReferral();
      updateConnectUI().catch(()=>{});
      hydrateProfileCacheFromTelegram().then((ok) => {
        if (!ok) return;
        renderPlans();
        renderStatus();
        renderProfile();
        renderReferral();
        updateConnectUI().catch(()=>{});
      }).catch(() => {});
      // Background refresh (silent, hard 4s timeout inside api()).
      loadPublicConfig().catch(() => {});
      loadOperator().catch((e) => { console.warn("operator load failed", e); });
      loadProfile().catch((e) => { console.error(e); const u = localUserFallback(); if(!u && !state.user) $("#userLabel").textContent="TASKO VPN"; });
    } catch(e) {
      console.error("init failed", e);
      try { bindUI(); renderPlans(); renderStatus(); renderProfile(); renderReferral(); renderSubGate(); } catch(_) {}
    }
  }
  init();
})();

