(() => {
  const tg = window.Telegram?.WebApp;
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const CANONICAL_BASE = "https://taskovpn-sub.pages.dev";
  const WORKER_BASE = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";
  const BOT_URL = "https://t.me/taskovpnbot";
  function apiBase(){ const h=(location.hostname||"").toLowerCase(); if(h.endsWith(".pages.dev")) return WORKER_BASE; return ""; }
  const RAW_API_BASE = String(window.__TASKO_API_BASE__ || (window.TASKO_CONFIG && window.TASKO_CONFIG.apiBase) || "").replace(/\/+$/, "");
  const API_BASE = RAW_API_BASE || apiBase();
  const state = {
    initData: tg?.initData || "",
    startParam: tg?.initDataUnsafe?.start_param || new URLSearchParams(location.search).get("tgWebAppStartParam") || "",
    user: null, profile: null, plans: [], device: /iphone|ipad|ipod/i.test(navigator.userAgent) ? "ios" : "android",
    operator: null, subUrl: "", token: localStorage.getItem("tasko_token") || "",
    adsgramBlockId: "", onclickaSpotId: "475158", payoutMethod: "card", quickKey: "",
  };
  function toast(msg) { const el = $("#toast"); if(!el) return; el.textContent = String(msg||""); el.classList.add("show"); clearTimeout(toast._t); toast._t = setTimeout(()=>el.classList.remove("show"),2400); }
  toast._t = null;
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
    const timeoutMs = Number(opts.timeoutMs || 8000);
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(new Error("timeout")), timeoutMs);
    try {
      const host = String(location.hostname || "").toLowerCase();
      const base = (host.endsWith(".pages.dev")) ? "https://taskovpn-edge.tabasaranbusinessman.workers.dev" : (API_BASE || "");
      const url = (typeof path === "string" && path.startsWith("/")) ? (base + path) : path;
      const res = await fetch(url, { method: opts.method||"GET", headers: {"Content-Type":"application/json", ...(opts.headers||{})}, body: opts.body?JSON.stringify(opts.body):undefined, signal: ctrl.signal });
      const text = await res.text();
      let data={}; try{data=text?JSON.parse(text):{};}catch{data={raw:text};}
      if(!res.ok) throw Object.assign(new Error(data.message||data.error||`HTTP ${res.status}`), {status:res.status,data});
      return data;
    } finally {
      clearTimeout(timer);
    }
  }
  function fmtDate(exp){ if(!exp) return ""; if(typeof exp==="number"){ const d=new Date(exp*1000); if(!isNaN(d)) return d.toLocaleDateString("ru-RU"); } const s=String(exp); const m=s.match(/^(\d{4})-(\d{2})-(\d{2})/); if(m) return `${m[3]}.${m[2]}.${m[1]}`; return s; }
  function getActiveLicense(){ const lics=state.profile?.licenses||[]; const now=Math.floor(Date.now()/1000); const active=lics.find(l=>{ const st=String(l.status||"").toLowerCase(); const exp=Number(l.expires_at||0); return (!st||st==="active") && (!exp||exp>now); }); return active||lics[0]||null; }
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

function buildUniversalSubUrl(token){
  const clean = String(token || "").trim();
  if (!clean) return CANONICAL_BASE;
  // Canonical CDN link (works in RF without foreign VPN). Same id formula as worker publishPersonalSub.
  const subId = _syncSha256Hex(clean.slice(0,24)).slice(0,16);
  return `https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/${encodeURIComponent(subId)}`;
}
async function buildSubUrl(token){ return buildUniversalSubUrl(token); }
  function renderQr(text){ const box=$("#qrBox"); if(!box) return; box.innerHTML=""; try{ if(window.qrcode){ const qr=window.qrcode(0,"M"); qr.addData(String(text)); qr.make(); const count=qr.getModuleCount(); const size=180; const cell=size/count; const svgNS="http://www.w3.org/2000/svg"; const svg=document.createElementNS(svgNS,"svg"); svg.setAttribute("viewBox",`0 0 ${size} ${size}`); svg.setAttribute("width",String(size)); svg.setAttribute("height",String(size)); svg.setAttribute("role","img"); const bg=document.createElementNS(svgNS,"rect"); bg.setAttribute("width",String(size)); bg.setAttribute("height",String(size)); bg.setAttribute("fill","#ffffff"); svg.appendChild(bg); let path=""; for(let r=0;r<count;r++){ for(let c=0;c<count;c++){ if(qr.isDark(r,c)){ const x=(c*cell).toFixed(2); const y=(r*cell).toFixed(2); const w=(cell+0.35).toFixed(2); path+=`M${x},${y}h${w}v${w}h-${w}z`; } } } const p=document.createElementNS(svgNS,"path"); p.setAttribute("d",path); p.setAttribute("fill","#090D16"); svg.appendChild(p); box.appendChild(svg); return; } }catch(e){ console.error("QR render failed",e); } box.innerHTML='<div class="qr-fallback">Не удалось сгенерировать QR. Скопируйте ссылку вручную.</div>'; }
  async function _updateConnectUICore(){ const lic=getActiveLicense(); const token=state.token||lic?.license_key||""; if(token){ state.token=token; localStorage.setItem("tasko_token",token); state.subUrl=await buildSubUrl(token); $("#subLink").textContent=state.subUrl; const sld=$("#subLinkDevices"); if(sld) sld.textContent=state.subUrl; $("#connectBtn").disabled=false; $("#copyBtn").disabled=false; $("#qrToggleBtn").disabled=false; } else { state.subUrl=""; const msg="Ссылки появятся после активации доступа."; $("#subLink").textContent=msg; const sld=$("#subLinkDevices"); if(sld) sld.textContent=msg; $("#connectBtn").disabled=false; $("#copyBtn").disabled=true; $("#qrToggleBtn").disabled=true; const wrap=$("#qrWrap"); if(wrap){wrap.hidden=true;} $("#qrToggleBtn").textContent="Показать QR"; } }
  async function updateConnectUI(){ await _updateConnectUICore(); try{gateAccessUI();}catch(_){} }
  function renderStatus(){ _renderStatusCore(); try{gateAccessUI();}catch(_){} }
  function _renderStatusCore(){ const lic=getActiveLicense(); const pill=$("#statusPill"); const meta=$("#statusMeta"); if(lic){ const exp=Number(lic.expires_at||0); const now=Math.floor(Date.now()/1000); const active=!exp||exp>now; $("#statusTitle").textContent=active?"Доступ активен":"Срок истёк"; $("#statusText").textContent=active?"Можно подключаться и пользоваться подпиской.":"Оформите новый тариф, чтобы продолжить."; pill.textContent=active?"Активна":"Истекла"; pill.className=`status-pill ${active?"ok":"warn"}`; const parts=[]; if(lic.plan) parts.push(String(lic.plan).toUpperCase()); if(exp) parts.push(`до ${fmtDate(exp)}`); meta.textContent=parts.join(" · "); } else { $("#statusTitle").textContent="Доступа пока нет"; $("#statusText").textContent="Активируйте пробный период на 3 дня или выберите тариф."; pill.textContent="Нет подписки"; pill.className="status-pill"; meta.textContent=""; } }
  function renderPlans(){ const plans=state.plans.length?state.plans:[{id:"m1",days:30,price_rub:59,price_stars:34,title:"1 месяц"},{id:"m3",days:90,price_rub:149,price_stars:86,title:"3 месяца"},{id:"m6",days:180,price_rub:249,price_stars:143,title:"6 месяцев"},{id:"m12",days:365,price_rub:399,price_stars:228,title:"12 месяцев"}]; const root=$("#plansList"); if(!root) return; root.innerHTML=""; plans.forEach(p=>{ const el=document.createElement("div"); el.className="plan"; const rub=p.price_rub??p.rub??0; const stars=p.price_stars??p.stars??0; el.innerHTML=`<div class="plan-main"><div class="plan-title">${p.title}</div><div class="plan-meta">${p.days} дн. · ${rub} ₽ · ${stars} Stars</div><div class="plan-pay-badge">Карта · СБП · Stars · CryptoBot</div></div><div class="plan-actions"><button class="small-btn primary" data-buy="platega_card" data-plan="${p.id}">Карта</button><button class="small-btn" data-buy="platega_sbp" data-plan="${p.id}">СБП</button><button class="small-btn" data-buy="stars" data-plan="${p.id}">Stars</button><button class="small-btn" data-buy="crypto" data-plan="${p.id}">CryptoBot</button></div>`; root.appendChild(el); }); }
  async function loadOperator(){ try{ const op=await api("/api/operator"); state.operator=op; $("#operatorHint").textContent = op?.operator ? `Оператор: ${op.operator}. Ссылка подбирается автоматически.` : "Оператор определится автоматически при подключении."; }catch{ $("#operatorHint").textContent="Оператор определится автоматически при подключении."; } }
  function renderReferral(){ const uid=state.user?.id||state.profile?.user?.id; const ref=state.profile?.referral||{}; const link=ref.link||(uid?`${BOT_URL}?start=ref_${uid}`:"Откройте мини-приложение в Telegram, чтобы получить ссылку."); $("#refLink").textContent=link; $("#refInvited").textContent=String(ref.invited??0); $("#refPaid").textContent=String(ref.paid??0); $("#refBonus").textContent=String(ref.bonus_days??0); renderPartner(); }
  function renderPartner(){ const p=state.profile||{}; const bal=Number(p.balance_rub||0); const total=Number(p.total_earned_rub||0); const minP=Number(p.min_payout_rub||500); const pct=Math.max(0, Math.min(100, (bal/minP)*100)); const b=$("#refBalanceRub"); if(b) b.textContent=String(bal); const t=$("#refTotalRub"); if(t) t.textContent=String(total); const bar=$("#payoutProgressBar"); if(bar) bar.style.width=pct+"%"; const lbl=$("#payoutProgressLabel"); if(lbl) lbl.textContent=`${Math.min(bal,minP)} / ${minP} ₽`; const ph=$("#payoutHint"); if(ph) ph.textContent = bal>=minP ? "Доступен вывод средств." : `Минимум для вывода: ${minP} ₽.`; const hist=$("#payoutHistory"); if(hist){ const items=Array.isArray(p.payout_requests)?p.payout_requests:[]; hist.innerHTML = items.length ? items.map(r=>`<div class="payout-item"><div><div>${Number(r.amount_rub||0)} ₽ · ${String(r.method||"").toUpperCase()}</div><div class="payout-item-status">${String(r.created_at||"").slice(0,10)}</div></div><div class="payout-item-status">${escapeHtml(String(r.status||"pending"))}</div></div>`).join("") : '<div class="hint">Заявок на вывод пока нет.</div>'; } const ab=$("#adsgramBlockId"); state.adsgramBlockId = String(p.adsgram_block_id||""); }
  function escapeHtml(s){ return String(s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c])); }

  function renderProfile(){ const u = tg?.initDataUnsafe?.user || state.user || state.profile?.user || null; const name=[u?.first_name,u?.last_name].filter(Boolean).join(" ")||u?.username||"Пользователь"; const uname=u?.username?`@${u.username}`:"@user"; const id=u?.id?String(u.id):"—"; const an=$("#accountName"); if(an) an.textContent=name; const au=$("#accountUser"); if(au) au.textContent=uname; const ai=$("#accountId"); if(ai) ai.textContent=id; setUserLabel(u); const pill=$("#accountPill"); const lic=getActiveLicense(); if(pill){ if(lic){ const exp=Number(lic.expires_at||0); const active=!exp || exp>Math.floor(Date.now()/1000); pill.textContent=active?"Активна":"Истекла"; pill.className=`status-pill ${active?"ok":"warn"}`; } else { pill.textContent="Нет подписки"; pill.className="status-pill"; } } }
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
  async function loadProfile(){
    const local = localUserFallback();
    if (local) { state.user = local; setUserLabel(local); }
    if(!state.initData){
      if (local) { setUserLabel(local); } else { $("#userLabel").textContent="Откройте в Telegram"; }
      renderStatus(); renderPlans(); await updateConnectUI(); renderReferral(); renderProfile(); renderProfile(); renderProfile(); return;
    }
    try {
      const auth=await api("/api/webapp/auth",{method:"POST",body:{initData:state.initData}});
      state.user=auth.user || local || state.user;
      setUserLabel(state.user);
      const prof=await api("/api/webapp/profile",{method:"POST",body:{initData:state.initData,start_param:state.startParam}});
      state.profile=prof; state.plans=prof.plans||[];
      const lic=getActiveLicense(); if(lic?.license_key){ state.token=lic.license_key; localStorage.setItem("tasko_token",state.token); }
    } catch(e) {
      if (local) { state.user = local; setUserLabel(local); }
      console.warn("profile load failed", e);
      // keep local fallback visible; server data unavailable
    }
    renderStatus(); renderPlans(); await updateConnectUI(); renderReferral(); renderProfile();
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
      toast("Рекламный модуль не загрузился. Откройте задания спонсоров.");
        try { openTasksModal(); } catch {}
        return;
      }
      if(!shown){
        toast("Просмотр не завершён. Попробуйте ещё раз или откройте задания спонсоров.");
        return;
      }

      const res = await api("/api/webapp/adsgram/reward", {method:"POST", body:{initData:state.initData}});
      if(res.ok){ toast(res.already_claimed ? "Уже начислено" : "Начислен +1 день"); try{ await loadProfile(); }catch{} }
      else toast(res.message||"Не удалось начислить награду");
    }catch(e){
      console.warn("watchRewardedAd failed", e);
      toast((e && e.data && e.data.message) || "Не удалось показать ролик. Попробуйте позже.");
    }
  }
  const watchAdsgram = watchRewardedAd;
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

  function hideSplash(){
    const splash = document.getElementById("splash");
    if(!splash || splash.dataset.hidden === "1") return;
    splash.dataset.hidden = "1";
    splash.classList.add("hidden");
    splash.classList.add("hide");
    splash.setAttribute("aria-hidden","true");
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
    const no=document.getElementById('noAccessBlock');
    const yes=document.getElementById('accessBlock');
    if(no) no.hidden=!!ok;
    if(yes) yes.hidden=!ok;
    const sl2=document.getElementById('subLinkDevices');
    if(sl2){ sl2.textContent = ok ? (state.subUrl || sl2.textContent) : 'Сначала активируйте пробный период или оформите подписку.'; }
    if(!ok){
      state.subUrl="";
      const sl=document.getElementById('subLink'); if(sl) sl.textContent='Ссылка появится после активации.';
      const qr=document.getElementById('qrWrap'); if(qr) qr.hidden=true;
      const copyBtn=document.getElementById('copyBtn'); if(copyBtn) copyBtn.disabled=true;
      const qrBtn=document.getElementById('qrToggleBtn'); if(qrBtn){ qrBtn.disabled=true; qrBtn.textContent='Показать QR'; }
    }
  }
  async function init(){ 
    const splashFailsafe = setTimeout(hideSplash, 2000);
    try {
      if(tg){ tg.ready(); tg.expand(); tg.setHeaderColor?.("#090D16"); tg.setBackgroundColor?.("#090D16"); }
      bindUI();
      $$(".seg").forEach(b=>b.classList.toggle("active", b.dataset.device===state.device));
      renderPlans(); await updateConnectUI(); renderStatus(); renderReferral(); renderProfile(); renderProfile();
      try { await loadOperator(); } catch(e) { console.warn("operator load failed", e); }
      try { await loadProfile(); } catch(e) { console.error(e); $("#userLabel").textContent="TASKO VPN"; }
      updateConnectUI(); renderStatus(); renderReferral();
    } finally {
      clearTimeout(splashFailsafe);
      hideSplash();
    }
  }
  init();
})();

