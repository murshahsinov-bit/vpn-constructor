(() => {
  const tg = window.Telegram?.WebApp;
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const state = {
    initData: tg?.initData || "",
    user: null,
    profile: null,
    plans: [],
    device: /iphone|ipad|ipod/i.test(navigator.userAgent) ? "ios" : "android",
    operator: null,
    subUrl: "",
    token: localStorage.getItem("tasko_token") || "",
  };

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), 2200);
  }

  function setScreen(name) {
    $$(".screen").forEach((s) => s.classList.add("hidden"));
    const el = document.getElementById(`screen-${name}`);
    if (el) el.classList.remove("hidden");
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.screen === name));
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      method: opts.method || "GET",
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
    if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { status: res.status, data });
    return data;
  }

  function fmtDate(exp) {
    if (!exp) return "";
    if (typeof exp === "number") {
      const d = new Date(exp * 1000);
      if (!isNaN(d)) return d.toLocaleDateString("ru-RU");
    }
    const s = String(exp);
    const m = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (m) return `${m[3]}.${m[2]}.${m[1]}`;
    return s;
  }

  function getActiveLicense() {
    const lics = state.profile?.licenses || [];
    const now = Math.floor(Date.now() / 1000);
    const active = lics.find((l) => {
      const st = String(l.status || "").toLowerCase();
      const exp = Number(l.expires_at || 0);
      return (!st || st === "active") && (!exp || exp > now);
    });
    return active || lics[0] || null;
  }

  function buildSubUrl(token) {
    const base = location.origin;
    const deviceId = getDeviceId();
    const op = state.operator?.plmn ? `&operator=${encodeURIComponent(state.operator.plmn)}` : "";
    return `${base}/sub/incy.txt?token=${encodeURIComponent(token)}${deviceId ? `&device_id=${encodeURIComponent(deviceId)}` : ""}${op}`;
  }

  function getDeviceId() {
    let id = localStorage.getItem("tasko_device_id");
    if (!id) {
      id = (crypto.randomUUID ? crypto.randomUUID() : `dev-${Math.random().toString(16).slice(2)}${Date.now()}`);
      localStorage.setItem("tasko_device_id", id);
    }
    return id;
  }

  function updateConnectUI() {
    const lic = getActiveLicense();
    const token = state.token || lic?.license_key || "";
    if (token) {
      state.token = token;
      localStorage.setItem("tasko_token", token);
      state.subUrl = buildSubUrl(token);
      $("#subLink").textContent = state.subUrl;
      $("#connectBtn").disabled = false;
      $("#copyBtn").disabled = false;
      $("#qrToggleBtn").disabled = false;
    } else {
      state.subUrl = "";
      $("#subLink").textContent = "Сначала активируйте пробный период или оформите подписку.";
      $("#connectBtn").disabled = false;
      $("#copyBtn").disabled = true;
      $("#qrToggleBtn").disabled = true;
    }
  }

  function renderStatus() {
    const lic = getActiveLicense();
    const pill = $("#statusPill");
    const meta = $("#statusMeta");
    if (lic) {
      const exp = Number(lic.expires_at || 0);
      const now = Math.floor(Date.now() / 1000);
      const active = !exp || exp > now;
      $("#statusTitle").textContent = active ? "Доступ активен" : "Срок доступа истёк";
      $("#statusText").textContent = active ? "Можно подключаться и пользоваться подпиской." : "Оформите новый тариф, чтобы продолжить.";
      pill.textContent = active ? "Активна" : "Истекла";
      pill.className = `status-pill ${active ? "ok" : "warn"}`;
      const parts = [];
      if (lic.plan) parts.push(String(lic.plan).toUpperCase());
      if (exp) parts.push(`до ${fmtDate(exp)}`);
      meta.textContent = parts.join(" · ");
    } else {
      $("#statusTitle").textContent = "Доступа пока нет";
      $("#statusText").textContent = "Активируйте пробный период на 3 дня или выберите тариф.";
      pill.textContent = "Нет подписки";
      pill.className = "status-pill";
      meta.textContent = "";
    }
  }

  function renderPlans() {
    const plans = state.plans.length ? state.plans : [
      {id:"m1", days:30, price_rub:59, price_stars:34, title:"1 месяц"},
      {id:"m3", days:90, price_rub:149, price_stars:86, title:"3 месяца"},
      {id:"m6", days:180, price_rub:249, price_stars:143, title:"6 месяцев"},
      {id:"m12", days:365, price_rub:399, price_stars:228, title:"12 месяцев"},
    ];
    const root = $("#plansList");
    root.innerHTML = "";
    plans.forEach((p) => {
      const el = document.createElement("div");
      el.className = "plan";
      el.innerHTML = `
        <div class="plan-main">
          <div class="plan-title">${p.title}</div>
          <div class="plan-meta">${p.days} дней · ${p.price_rub} ₽ · ${p.price_stars} Stars</div>
        </div>
        <div class="plan-actions">
          <button class="small-btn primary" data-buy="platega_card" data-plan="${p.id}">Карта</button>
          <button class="small-btn" data-buy="platega_sbp" data-plan="${p.id}">СБП</button>
          <button class="small-btn" data-buy="stars" data-plan="${p.id}">Stars</button>
          <button class="small-btn" data-buy="crypto" data-plan="${p.id}">CryptoBot</button>
        </div>`;
      root.appendChild(el);
    });
  }

  async function loadOperator() {
    try {
      const op = await api("/api/operator");
      state.operator = op;
      if (op?.operator) $("#operatorHint").textContent = `Оператор: ${op.operator}. Ссылка подписки подстроится автоматически.`;
      else $("#operatorHint").textContent = "Оператор определится автоматически при подключении.";
    } catch {
      $("#operatorHint").textContent = "Оператор определится автоматически при подключении.";
    }
  }

  async function loadProfile() {
    if (!state.initData) {
      $("#userLabel").textContent = "Откройте в Telegram";
      renderStatus(); renderPlans(); updateConnectUI();
      return;
    }
    const auth = await api("/api/webapp/auth", { method: "POST", body: { initData: state.initData } });
    state.user = auth.user;
    const name = [auth.user?.first_name, auth.user?.last_name].filter(Boolean).join(" ") || auth.user?.username || "Аккаунт";
    $("#userLabel").textContent = name;
    const prof = await api("/api/webapp/profile", { method: "POST", body: { initData: state.initData } });
    state.profile = prof;
    state.plans = prof.plans || [];
    const lic = getActiveLicense();
    if (lic?.license_key) { state.token = lic.license_key; localStorage.setItem("tasko_token", state.token); }
    renderStatus();
    renderPlans();
    updateConnectUI();
    renderReferral();
  }

  function renderReferral() {
    const uid = state.user?.id;
    if (!uid) { $("#refLink").textContent = "Откройте мини-приложение из Telegram, чтобы получить ссылку."; return; }
    const link = `https://t.me/taskovpnbot?start=ref${uid}`;
    $("#refLink").textContent = link;
  }

  async function activateTrial() {
    const btn = $("#trialBtn");
    btn.disabled = true;
    $("#trialHint").textContent = "Активируем...";
    try {
      const deviceId = getDeviceId();
      const res = await api("/api/trial", { method: "POST", body: { device_id: deviceId, device: state.device } });
      if (res.token) {
        state.token = res.token;
        localStorage.setItem("tasko_token", res.token);
        $("#trialHint").textContent = "Пробный период активирован. Ссылка подписки готова.";
        toast("Пробный период активирован");
        updateConnectUI();
        // refresh profile if possible
        if (state.initData) { try { await loadProfile(); } catch {} }
        renderStatus();
      } else {
        $("#trialHint").textContent = "Пробный период активирован.";
      }
    } catch (e) {
      const msg = e.data?.message || e.data?.error || "Не удалось активировать пробный период.";
      $("#trialHint").textContent = msg;
      toast(msg);
    } finally {
      btn.disabled = false;
    }
  }

  async function buy(planId, method) {
    if (!state.initData) { toast("Откройте мини-приложение в Telegram"); return; }
    try {
      if (method === "stars") {
        const res = await api("/api/webapp/stars-invoice", { method: "POST", body: { initData: state.initData, plan_id: planId } });
        if (res.invoice_link) {
          if (tg?.openInvoice) {
            tg.openInvoice(res.invoice_link, (status) => {
              if (status === "paid") { toast("Оплата получена"); loadProfile().catch(()=>{}); }
              else if (status === "cancelled") { toast("Оплата отменена"); }
              else { toast("Статус платежа: " + status); }
            });
          } else {
            window.open(res.invoice_link, "_blank");
          }
        }
        return;
      }
      if (method === "platega_card" || method === "platega_sbp") {
        const m = method === "platega_sbp" ? "sbp" : "card";
        const res = await api("/api/webapp/platega", { method: "POST", body: { initData: state.initData, plan_id: planId, method: m } });
        if (res.redirect_url) {
          if (tg?.openLink) tg.openLink(res.redirect_url); else window.open(res.redirect_url, "_blank");
        }
        return;
      }
      if (method === "crypto") {
        // CryptoBot: open bot purchase flow
        const botUrl = "https://t.me/taskovpnbot";
        const url = `${botUrl}?start=buy_${encodeURIComponent(planId)}`;
        if (tg?.openTelegramLink) tg.openTelegramLink(url); else window.open(url, "_blank");
        return;
      }
    } catch (e) {
      toast(e.data?.error || e.message || "Ошибка оплаты");
    }
  }

  function bindUI() {
    $$(".tab").forEach((b) => b.addEventListener("click", () => setScreen(b.dataset.screen)));
    $$(".seg").forEach((b) => b.addEventListener("click", () => {
      $$(".seg").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.device = b.dataset.device;
      const lic = getActiveLicense();
      if (state.token || lic?.license_key) updateConnectUI();
    }));
    $("#refreshBtn").addEventListener("click", async () => { toast("Обновляем..."); try { await loadProfile(); } catch(e){ toast("Не удалось обновить"); } });
    $("#connectBtn").addEventListener("click", () => {
      if (!state.subUrl) { setScreen("plans"); toast("Сначала оформите доступ"); return; }
      const url = `incy://import-subscription?url=${encodeURIComponent(state.subUrl)}`;
      window.location.href = url;
      setTimeout(() => { if (tg?.openLink) { /* fallback */ } }, 800);
    });
    $("#copyBtn").addEventListener("click", async () => {
      if (!state.subUrl) return;
      try { await navigator.clipboard.writeText(state.subUrl); toast("Ссылка скопирована"); }
      catch { const ta=document.createElement('textarea'); ta.value=state.subUrl; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); toast("Ссылка скопирована"); }
    });
    $("#qrToggleBtn").addEventListener("click", () => {
      const wrap = $("#qrWrap");
      if (wrap.hidden) {
        if (!state.subUrl) return;
        $("#qrImg").src = `https://api.qrserver.com/v1/create-qr-code/?size=180x180&margin=0&data=${encodeURIComponent(state.subUrl)}`;
        wrap.hidden = false;
        $("#qrToggleBtn").textContent = "Скрыть QR";
      } else {
        wrap.hidden = true;
        $("#qrToggleBtn").textContent = "Показать QR";
      }
    });
    $("#trialBtn").addEventListener("click", activateTrial);
    $("#plansList").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-buy]");
      if (!btn) return;
      buy(btn.dataset.plan, btn.dataset.buy);
    });
    $("#copyRefBtn").addEventListener("click", async () => {
      const link = $("#refLink").textContent;
      if (!link || link.startsWith("Откройте")) return;
      try { await navigator.clipboard.writeText(link); toast("Ссылка скопирована"); } catch { toast("Не удалось скопировать"); }
    });
    $("#shareRefBtn").addEventListener("click", () => {
      const link = $("#refLink").textContent;
      if (!link || link.startsWith("Откройте")) return;
      const url = `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent("TASKO VPN — быстрый доступ к подписке")}`;
      if (tg?.openTelegramLink) tg.openTelegramLink(url); else window.open(url, "_blank");
    });
  }

  async function init() {
    if (tg) { tg.ready(); tg.expand(); tg.setHeaderColor?.("#090D16"); tg.setBackgroundColor?.("#090D16"); }
    bindUI();
    // set device toggle
    $$(".seg").forEach((b) => b.classList.toggle("active", b.dataset.device === state.device));
    renderPlans();
    updateConnectUI();
    renderStatus();
    await loadOperator();
    try { await loadProfile(); } catch (e) { console.error(e); $("#userLabel").textContent = "TASKO VPN"; }
    updateConnectUI();
    renderStatus();
  }

  init();
})();
