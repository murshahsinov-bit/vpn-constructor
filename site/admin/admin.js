(() => {
  const DEFAULT_API_BASE = (window.location && /^https?:/i.test(window.location.origin) ? window.location.origin : 'https://tasko.alwaysdata.net');
  const TOKEN_KEY = 'tasko_admin_token';
  const API_BASE_KEY = 'tasko_admin_api_base';
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const state = {
    apiBase: localStorage.getItem(API_BASE_KEY) || DEFAULT_API_BASE,
    token: localStorage.getItem(TOKEN_KEY) || '',
    config: null,
    overview: null,
  };

  function fmtTs(ts) {
    const n = Number(ts || 0);
    if (!n) return '—';
    const d = new Date(n * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleString('ru-RU', { hour12: false });
  }
  function fmtMoney(v) {
    const n = Number(v || 0);
    return new Intl.NumberFormat('ru-RU').format(n) + ' ₽';
  }
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function badge(status) {
    const s = String(status || '').toLowerCase();
    if (['active','paid','confirmed','success','succeeded','completed','ok','true'].includes(s)) return `<span class="badge ok">${esc(status)}</span>`;
    if (['revoked','failed','error','blocked','expired','cancelled','canceled','false'].includes(s)) return `<span class="badge bad">${esc(status)}</span>`;
    if (!s) return `<span class="badge">—</span>`;
    return `<span class="badge warn">${esc(status)}</span>`;
  }
  function setStatus(msg, kind='info') {
    const bar = $('#statusBar');
    bar.className = `status-bar ${kind}`;
    $('#statusText').textContent = msg;
  }
  function getToken() { return ($('#adminToken').value || '').trim(); }
  function headers(json=true) {
    const h = { 'X-Admin-Token': getToken() };
    if (json) h['Content-Type'] = 'application/json';
    return h;
  }
  async function api(path, opts={}) {
    const base = state.apiBase.replace(/\/+$/, '');
    const res = await fetch(base + path, {
      ...opts,
      headers: { ...(opts.headers || {}), ...(opts.body ? headers(true) : headers(false)) },
    });
    const text = await res.text();
    let data;
    try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
    if (!res.ok) {
      const msg = (data && (data.error || data.message || data.detail)) || `HTTP ${res.status}`;
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
    return data;
  }

  function setTab(name) {
    $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    $$('.tab').forEach(t => t.classList.toggle('active', t.id === `tab-${name}`));
    const titles = {
      overview: ['Обзор', 'Статистика, здоровье системы и последние события в одном месте.'],
      users: ['Пользователи', 'Бот/miniapp пользователи, поиск и контроль.'],
      licenses: ['Лицензии', 'Выдача, поиск, revoke, статусы подписок.'],
      payments: ['Платежи', 'История платежей и статусы провайдеров.'],
      broadcast: ['Рассылка / Канал', 'Единый коммуникационный контур: бот-рассылка и канал.'],
      settings: ['Настройки / Синхронизация', 'Главный мозг: конфиг, флаги, ссылки, контуры синхронизации.'],
    };
    const t = titles[name] || titles.overview;
    $('#pageTitle').textContent = t[0];
    $('#pageSubtitle').textContent = t[1];
  }

  function renderKv(el, rows) {
    el.innerHTML = rows.map(r => `
      <div class="kv-row">
        <div class="kv-key">${esc(r.k)}</div>
        <div class="kv-val ${r.cls || ''}">${r.html ?? esc(r.v ?? '—')}</div>
      </div>`).join('');
  }

  function renderTable(tableId, rows, cols) {
    const tb = $(`#${tableId} tbody`);
    if (!rows || !rows.length) {
      tb.innerHTML = `<tr><td colspan="${cols.length}" class="muted">Нет данных</td></tr>`;
      return;
    }
    tb.innerHTML = rows.map(r => `<tr>${cols.map(c => `<td>${c(r)}</td>`).join('')}</tr>`).join('');
  }

  function applyConfigToForm(cfg) {
    state.config = cfg || {};
    $('#cfgProjectName').value = cfg.projectName || '';
    $('#cfgBotUsername').value = cfg.botUsername || '';
    $('#cfgSupportUrl').value = cfg.supportUrl || '';
    $('#cfgChannelUrl').value = cfg.channelUrl || '';
    $('#cfgChannelId').value = cfg.channelId || '';
    $('#cfgWebappUrl').value = cfg.webappUrl || '';
    $('#cfgSiteUrl').value = cfg.siteUrl || '';
    $('#cfgAccent').value = (cfg.branding && cfg.branding.accent) || '#7c5cff';
    const ff = cfg.featureFlags || {};
    $('#ffTrial').checked = !!ff.trialEnabled;
    $('#ffPayments').checked = !!ff.paymentsEnabled;
    $('#ffReferrals').checked = !!ff.referralsEnabled;
    $('#ffTasks').checked = !!ff.tasksEnabled;
    $('#ffBroadcast').checked = !!ff.broadcastEnabled;
    $('#ffChannelSync').checked = !!ff.channelSyncEnabled;
    $('#ffMaintenance').checked = !!ff.maintenanceMode;
    const sync = cfg.sync || {};
    $('#syncBot').checked = !!sync.bot;
    $('#syncMiniapp').checked = !!sync.miniapp;
    $('#syncSite').checked = !!sync.site;
    $('#syncChannel').checked = !!sync.channel;
    const ann = cfg.announcements || {};
    $('#cfgGlobalBanner').value = ann.globalBanner || '';
    $('#cfgMiniappBanner').value = ann.miniappBanner || '';
    $('#cfgSiteBanner').value = ann.siteBanner || '';
    $('#cfgChannelTemplate').value = (cfg.channel && cfg.channel.defaultPostTemplate) || '';
    $('#channelPostId').value = cfg.channelId || '';
  }

  function collectConfigFromForm() {
    const base = state.config || {};
    return {
      ...base,
      projectName: $('#cfgProjectName').value.trim(),
      botUsername: $('#cfgBotUsername').value.trim(),
      supportUrl: $('#cfgSupportUrl').value.trim(),
      channelUrl: $('#cfgChannelUrl').value.trim(),
      channelId: $('#cfgChannelId').value.trim(),
      webappUrl: $('#cfgWebappUrl').value.trim(),
      siteUrl: $('#cfgSiteUrl').value.trim(),
      branding: { ...(base.branding || {}), accent: $('#cfgAccent').value.trim() || '#7c5cff', theme: 'dark' },
      featureFlags: {
        ...(base.featureFlags || {}),
        trialEnabled: $('#ffTrial').checked,
        paymentsEnabled: $('#ffPayments').checked,
        referralsEnabled: $('#ffReferrals').checked,
        tasksEnabled: $('#ffTasks').checked,
        broadcastEnabled: $('#ffBroadcast').checked,
        channelSyncEnabled: $('#ffChannelSync').checked,
        maintenanceMode: $('#ffMaintenance').checked,
      },
      sync: {
        ...(base.sync || {}),
        bot: $('#syncBot').checked,
        miniapp: $('#syncMiniapp').checked,
        site: $('#syncSite').checked,
        channel: $('#syncChannel').checked,
      },
      announcements: {
        ...(base.announcements || {}),
        globalBanner: $('#cfgGlobalBanner').value.trim(),
        miniappBanner: $('#cfgMiniappBanner').value.trim(),
        siteBanner: $('#cfgSiteBanner').value.trim(),
      },
      channel: {
        ...(base.channel || {}),
        defaultPostTemplate: $('#cfgChannelTemplate').value,
      },
    };
  }

  function renderSyncPills(sync) {
    const map = [
      ['бот', !!sync?.bot],
      ['mini app', !!sync?.miniapp],
      ['сайт', !!sync?.site],
      ['канал', !!sync?.channel],
    ];
    $('#syncPills').innerHTML = map.map(([name, ok]) => `<span class="pill ${ok ? 'ok' : 'bad'}">${name}</span>`).join('');
  }

  function renderTrendChart(days) {
    const host = $('#trendChart');
    if (!host) return;
    const rows = (Array.isArray(days) ? days : []).slice(-7).map(d => ({
      label: String(d && d.label || ''),
      registered: Math.max(0, Number(d && d.registered) || 0),
      active: Math.max(0, Number(d && d.active) || 0),
    }));
    if (!rows.length) {
      host.innerHTML = '<div class="muted tiny">Нет данных за последние 7 дней.</div>';
      return;
    }
    const W = 680, H = 200, padL = 38, padR = 14, padT = 16, padB = 30;
    const max = Math.max(1, ...rows.map(r => Math.max(r.registered, r.active)));
    const stepX = (W - padL - padR) / Math.max(1, rows.length - 1);
    const x = i => rows.length === 1 ? padL + (W - padL - padR) / 2 : padL + stepX * i;
    const y = v => padT + (H - padT - padB) * (1 - v / max);
    const pts = key => rows.map((r, i) => `${x(i)},${y(r[key])}`).join(' ');
    const grid = [0, 0.5, 1].map(f => `<line x1="${padL}" x2="${W - padR}" y1="${y(max * f)}" y2="${y(max * f)}" stroke="rgba(255,255,255,0.08)" stroke-width="1"></line><text x="${padL - 7}" y="${y(max * f) + 3.5}" text-anchor="end" fill="#8b93b0" font-size="10">${Math.round(max * f)}</text>`).join('');
    const labels = rows.map((r, i) => `<text x="${x(i)}" y="${H - 9}" text-anchor="middle" fill="#8b93b0" font-size="10">${esc(r.label)}</text>`).join('');
    const dots = key => rows.map((r, i) => `<circle cx="${x(i)}" cy="${y(r[key])}" r="3.2" fill="${key === 'active' ? '#7c5cff' : '#22c55e'}"><title>${esc(r.label)}: ${r[key]}</title></circle>`).join('');
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="График регистраций и активных подписок за 7 дней">${grid}<polyline fill="none" stroke="#22c55e" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="${pts('registered')}"></polyline><polyline fill="none" stroke="#7c5cff" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="${pts('active')}"></polyline>${dots('registered')}${dots('active')}${labels}</svg><div class="muted tiny"><span style="color:#22c55e">&#9679;</span> Регистрации &nbsp; <span style="color:#7c5cff">&#9679;</span> Активные подписки</div>`;
  }

  async function runAdminOps(kind) {
    const isWarm = kind === 'warm';
    const btn = $(isWarm ? '#warmPoolsBtn' : '#resetCacheBtn');
    const out = $('#opsResult');
    if (btn) btn.disabled = true;
    if (out) out.textContent = isWarm ? 'Прогреваю пулы...' : 'Сбрасываю кэш...';
    try {
      const data = await api(isWarm ? '/api/admin/pools/warm' : '/api/admin/cache/reset', { method: 'POST', body: JSON.stringify({}) });
      const msg = data.message || (isWarm ? 'Пулы прогреты.' : 'Кэш сброшен.');
      if (out) out.textContent = msg + (data.ts ? ` · ${fmtTs(data.ts)}` : '');
      setStatus(msg, 'ok');
    } catch (e) {
      if (out) out.textContent = e.message;
      setStatus(e.message, 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderOverview(data) {
    state.overview = data;
    const st = data.stats || {};
    $('#stUsers').textContent = st.users?.total ?? '—';
    $('#stUsersMeta').textContent = `всего в системе`;
    $('#stNewUsers').textContent = st.users?.new_24h ?? '—';
    $('#stActiveLic').textContent = st.licenses?.active ?? '—';
    $('#stLicMeta').textContent = `из ${st.licenses?.total ?? '—'}`;
    $('#stPaid').textContent = st.payments?.paid ?? '—';
    $('#stPayMeta').textContent = `из ${st.payments?.total ?? '—'} платежей`;
    $('#stRevenue').textContent = fmtMoney(st.payments?.revenue_rub || 0);
    $('#stRevenue30').textContent = `30д: ${fmtMoney(st.payments?.revenue_30d_rub || 0)}`;
    $('#stTrials').textContent = st.trials?.total ?? '—';
    $('#stRefs').textContent = `рефералов: ${st.referrals?.rewarded ?? '—'}`;
    renderTrendChart(Array.isArray(data.trend) ? data.trend : []);

    const sync = data.sync || {};
    renderSyncPills({ bot: sync.bot, miniapp: sync.miniapp, site: sync.site, channel: sync.channel });
    renderKv($('#healthKv'), [
      { k: 'Worker', v: 'taskovpn-edge', cls: 'good' },
      { k: 'D1', html: sync.d1 ? '<span class="badge ok">connected</span>' : '<span class="badge bad">no db</span>' },
      { k: 'BOT_TOKEN', html: sync.botTokenConfigured ? '<span class="badge ok">configured</span>' : '<span class="badge bad">missing</span>' },
      { k: 'ADMIN_TOKEN', html: sync.adminTokenConfigured ? '<span class="badge ok">configured</span>' : '<span class="badge bad">missing</span>' },
      { k: 'Время', v: fmtTs(data.generated_at) },
    ]);
    const snapexWebhookOk = !!sync.snapexWebhookSecretConfigured;
    const snapexApiOk = !!sync.snapexApiKeyConfigured;
    renderKv($('#syncKv'), [
      { k: 'Bot', html: sync.bot ? '<span class="badge ok">sync</span>' : '<span class="badge bad">off</span>' },
      { k: 'Mini App', html: sync.miniapp ? '<span class="badge ok">sync</span>' : '<span class="badge bad">off</span>' },
      { k: 'Сайт', html: sync.site ? '<span class="badge ok">sync</span>' : '<span class="badge bad">off</span>' },
      { k: 'Канал', html: sync.channel ? '<span class="badge ok">ready</span>' : '<span class="badge warn">check token/channel</span>' },
      { k: 'SnapEX API key', html: snapexApiOk ? '<span class="badge ok">Configured</span>' : '<span class="badge bad">Not configured</span>' },
      { k: 'SnapEX webhook secret', html: snapexWebhookOk ? '<span class="badge ok">Configured</span>' : '<span class="badge bad">Not configured</span>' },
      { k: 'Public config', v: state.apiBase.replace(/\/+$/,'') + '/api/public/config' },
    ]);

    const recent = data.recent || {};
    renderTable('recentPaymentsTable', recent.payments || [], [
      r => esc(fmtTs(r.updated_at || r.created_at)),
      r => esc(r.user_id || '—'),
      r => esc(r.plan || '—'),
      r => esc(r.amount_rub != null ? `${r.amount_rub} ${r.currency || 'RUB'}` : '—'),
      r => badge(r.status),
      r => esc(r.provider || '—'),
    ]);
    renderTable('recentLicensesTable', recent.licenses || [], [
      r => esc(fmtTs(r.updated_at || r.created_at)),
      r => esc(r.user_id || '—'),
      r => esc(r.plan || '—'),
      r => badge(r.status),
      r => esc(fmtTs(r.expires_at)),
      r => `<span class="mono">${esc(r.license_key_masked || '—')}</span>`,
    ]);

    if (data.config) applyConfigToForm(data.config);
  }

  async function loadOverview() {
    setStatus('Загружаю обзор...', 'info');
    const data = await api('/api/admin/overview');
    renderOverview(data);
    setStatus('Обзор загружен. Панель синхронизирована с Worker/D1.', 'ok');
  }

  async function ping() {
    const data = await api('/api/admin/ping');
    setStatus(`Pong: edge=${data.edge || 'ok'}, db=${data.db ? 'ok' : 'fail'}, latency=${data.db_latency_ms ?? '—'}ms`, data.db ? 'ok' : 'err');
  }

  async function loadUsers() {
    const q = $('#usersQuery').value.trim();
    const data = await api('/api/admin/users?limit=100' + (q ? `&q=${encodeURIComponent(q)}` : ''));
    renderTable('usersTable', data.items || [], [
      r => `<span class="mono">${esc(r.user_id)}</span>`,
      r => esc(r.username ? '@' + r.username : '—'),
      r => esc([r.first_name, r.last_name].filter(Boolean).join(' ') || '—'),
      r => esc(r.language_code || '—'),
      r => Number(r.is_blocked) ? badge('blocked') : badge('active'),
      r => esc(fmtTs(r.created_at)),
      r => esc(fmtTs(r.updated_at)),
    ]);
  }

  async function loadLicenses() {
    const q = $('#licensesQuery').value.trim();
    const data = await api('/api/admin/licenses?limit=100' + (q ? `&q=${encodeURIComponent(q)}` : ''));
    renderTable('licensesTable', data.items || [], [
      r => `<span class="mono">${esc(r.user_id || '—')}</span>`,
      r => esc(r.plan || '—'),
      r => badge(r.status || (Number(r.expires_at||0) > Date.now()/1000 ? 'active' : 'expired')),
      r => esc(fmtTs(r.expires_at)),
      r => esc(fmtTs(r.updated_at)),
      r => `<span class="mono">${esc(r.license_key_masked || '—')}</span>`,
    ]);
  }

  async function loadPayments() {
    const q = $('#paymentsQuery').value.trim();
    const data = await api('/api/admin/payments?limit=100' + (q ? `&q=${encodeURIComponent(q)}` : ''));
    renderTable('paymentsTable', data.items || [], [
      r => esc(fmtTs(r.updated_at || r.created_at)),
      r => `<span class="mono">${esc(r.tx_id || '—')}</span>`,
      r => `<span class="mono">${esc(r.user_id || '—')}</span>`,
      r => esc(r.plan || '—'),
      r => esc(r.amount_rub != null ? `${r.amount_rub} ${r.currency || 'RUB'}` : '—'),
      r => badge(r.status),
      r => esc(r.provider || '—'),
    ]);
  }

  async function recheckPendingPayments() {
    const btn = $('#paymentsRecheckBtn');
    const out = $('#paymentsRecheckResult');
    if (btn) btn.disabled = true;
    if (out) {
      out.textContent = 'Проверяю зависшие SnapEX-платежи...';
      out.className = 'tiny recheck-result';
    }
    setStatus('Перепроверяю зависшие платежи (24ч)...', 'info');
    try {
      const data = await api('/api/admin/payments/recheck', { method: 'POST', body: JSON.stringify({}) });
      const checked = Number(data.checked ?? 0);
      const paidIssued = Number(data.paid_issued ?? 0);
      const windowHours = Number(data.window_hours ?? 24);
      const msg = `Перепроверка завершена: проверено ${checked}, оплачено/выдано ${paidIssued} (окно ${windowHours}ч).`;
      if (out) {
        out.textContent = msg;
        out.className = 'tiny recheck-result ' + (paidIssued > 0 ? 'ok' : 'muted');
      }
      setStatus(msg, 'ok');
      await loadPayments().catch(() => {});
      await loadOverview().catch(() => {});
      return data;
    } catch (e) {
      if (out) {
        out.textContent = 'Ошибка перепроверки: ' + e.message;
        out.className = 'tiny recheck-result err';
      }
      setStatus('Ошибка перепроверки: ' + e.message, 'err');
      throw e;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function issueLicense() {
    const body = {
      plan: $('#issuePlan').value.trim() || 'm1',
      days: Number($('#issueDays').value || 30),
      user_id: $('#issueUserId').value.trim(),
      device: $('#issueDevice').value.trim() || 'any',
    };
    const data = await api('/api/admin/issue', { method: 'POST', body: JSON.stringify(body) });
    $('#issueResult').textContent = JSON.stringify(data, null, 2);
    setStatus('Лицензия выдана.', 'ok');
    await loadOverview().catch(() => {});
  }

  async function revokeTarget() {
    const target = $('#revokeTarget').value.trim();
    if (!target) throw new Error('Укажи user_id или license key');
    const body = target.startsWith('SVS1.') ? { token: target } : { user_id: target };
    const data = await api('/api/admin/revoke', { method: 'POST', body: JSON.stringify(body) });
    $('#revokeResult').textContent = JSON.stringify(data, null, 2);
    setStatus('Revoke выполнен.', 'ok');
    await loadOverview().catch(() => {});
  }

  async function sendBroadcast() {
    const body = {
      text: $('#broadcastText').value.trim(),
      limit: Number($('#broadcastLimit').value || 100),
      offset: Number($('#broadcastOffset').value || 0),
    };
    const data = await api('/api/admin/broadcast', { method: 'POST', body: JSON.stringify(body) });
    $('#broadcastResult').textContent = JSON.stringify(data, null, 2);
    setStatus(`Рассылка завершена: sent=${data.sent ?? 0}, failed=${data.failed ?? 0}`, 'ok');
  }

  async function postToChannel() {
    const body = {
      channel_id: $('#channelPostId').value.trim(),
      text: $('#channelPostText').value.trim(),
    };
    const data = await api('/api/admin/channel/post', { method: 'POST', body: JSON.stringify(body) });
    $('#channelPostResult').textContent = JSON.stringify(data, null, 2);
    setStatus('Пост отправлен в канал.', 'ok');
  }

  async function loadConfig() {
    const data = await api('/api/admin/config');
    applyConfigToForm(data.config || {});
    $('#configResult').textContent = JSON.stringify(data.config || {}, null, 2);
    return data.config;
  }

  async function saveConfig() {
    const cfg = collectConfigFromForm();
    const data = await api('/api/admin/config', { method: 'POST', body: JSON.stringify({ config: cfg, actor: 'admin_panel_ui' }) });
    applyConfigToForm(data.config || cfg);
    $('#configResult').textContent = JSON.stringify(data.config || {}, null, 2);
    setStatus('Настройки сохранены. Бот/miniapp/сайт будут читать их через API.', 'ok');
    await loadOverview().catch(() => {});
  }

  function bind() {
    $('#adminToken').value = state.token;
    $('#apiBaseLabel').textContent = state.apiBase;
    $$('.nav-item').forEach(btn => btn.addEventListener('click', () => setTab(btn.dataset.tab)));
    $('#saveTokenBtn').addEventListener('click', () => {
      state.token = getToken();
      localStorage.setItem(TOKEN_KEY, state.token);
      setStatus(state.token ? 'Токен сохранён локально в браузере.' : 'Токен очищен.', 'info');
    });
    $('#toggleTokenBtn').addEventListener('click', () => {
      const i = $('#adminToken');
      i.type = i.type === 'password' ? 'text' : 'password';
    });
    $('#refreshBtn').addEventListener('click', () => loadOverview().catch(e => setStatus(e.message, 'err')));
    const warmPoolsBtn = $('#warmPoolsBtn');
    if (warmPoolsBtn) warmPoolsBtn.addEventListener('click', () => runAdminOps('warm').catch(e => setStatus(e.message, 'err')));
    const resetCacheBtn = $('#resetCacheBtn');
    if (resetCacheBtn) resetCacheBtn.addEventListener('click', () => runAdminOps('reset').catch(e => setStatus(e.message, 'err')));
    $('#pingBtn').addEventListener('click', () => ping().catch(e => setStatus(e.message, 'err')));
    $('#usersSearchBtn').addEventListener('click', () => loadUsers().catch(e => setStatus(e.message, 'err')));
    $('#licensesSearchBtn').addEventListener('click', () => loadLicenses().catch(e => setStatus(e.message, 'err')));
    $('#paymentsSearchBtn').addEventListener('click', () => loadPayments().catch(e => setStatus(e.message, 'err')));
    const recheckBtn = $('#paymentsRecheckBtn');
    if (recheckBtn) recheckBtn.addEventListener('click', () => recheckPendingPayments().catch(() => {}));
    $('#issueBtn').addEventListener('click', () => issueLicense().catch(e => { $('#issueResult').textContent = e.message; setStatus(e.message, 'err'); }));
    $('#revokeBtn').addEventListener('click', () => revokeTarget().catch(e => { $('#revokeResult').textContent = e.message; setStatus(e.message, 'err'); }));
    $('#broadcastBtn').addEventListener('click', () => sendBroadcast().catch(e => { $('#broadcastResult').textContent = e.message; setStatus(e.message, 'err'); }));
    $('#channelPostBtn').addEventListener('click', () => postToChannel().catch(e => { $('#channelPostResult').textContent = e.message; setStatus(e.message, 'err'); }));
    $('#reloadConfigBtn').addEventListener('click', () => loadConfig().then(() => setStatus('Конфиг перезагружен.', 'ok')).catch(e => setStatus(e.message, 'err')));
    $('#saveConfigBtn').addEventListener('click', () => saveConfig().catch(e => { $('#configResult').textContent = e.message; setStatus(e.message, 'err'); }));
    $('#fillChannelTemplateBtn').addEventListener('click', () => {
      const tpl = $('#cfgChannelTemplate').value || '🚀 TASKO VPN обновление\n\n{message}\n\n{link}';
      $('#channelPostText').value = tpl.replace('{message}', 'Новый апдейт уже в работе.').replace('{link}', $('#cfgChannelUrl').value || 'https://t.me/taskovpn_official');
    });

    // pre-load when token exists
    if (state.token) {
      loadOverview().catch(e => setStatus(e.message, 'err'));
    }
  }

  bind();
})();
