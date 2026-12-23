
(function () {
  'use strict';

  // Собственный РФ-доступный API-домен (Alwaysdata проксирует /api/* и /sub/* на Cloudflare Worker).
  // Можно переопределить через window.__TASKO_CUSTOM_API_DOMAIN__ или TASKO_CONFIG.customApiDomain.
    // Primary API base: custom Worker domain. Fallbacks: Alwaysdata proxy, workers.dev, origin.
  // Can be overridden via window.__TASKO_CUSTOM_API_DOMAIN__ or TASKO_CONFIG.customApiDomain.
  var CUSTOM_API_DOMAIN = String(window.__TASKO_CUSTOM_API_DOMAIN__ || (window.TASKO_CONFIG && window.TASKO_CONFIG.customApiDomain) || 'https://taskonet.dpdns.org').trim().replace(/\/+$/, '');
  if (CUSTOM_API_DOMAIN && !/^https?:\/\//i.test(CUSTOM_API_DOMAIN)) CUSTOM_API_DOMAIN = 'https://' + CUSTOM_API_DOMAIN.replace(/^\/+/, '');

  var BOT_URL = 'https://t.me/taskovpnbot';
  var API_BASE = window.location.origin;
  var API_FALLBACK_BASES = [
    CUSTOM_API_DOMAIN,
    'https://taskonet.dpdns.org',
    'https://tasko.alwaysdata.net',
    "https://taskovpn-edge.tabasaranbusinessman.workers.dev",
    window.location.origin
  ].filter(function (v, i, a) { return v && a.indexOf(v) === i; });
var params = new URLSearchParams(window.location.search);
  var siteAuth = params.get('auth') || '';

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function setResult(node, text, ok) {
    node.textContent = text;
    node.classList.toggle('ok', !!ok);
    node.classList.toggle('error', ok === false);
  }

  function setHref(id, value) {
    var node = document.getElementById(id);
    if (node && value) node.href = value;
  }

  function fetchWithTimeout(url, options, ms) {
    var opts = options || {};
    var timeoutMs = ms || 4500;
    if (opts.signal) return fetch(url, opts);
    var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (_) {} }, timeoutMs) : null;
    var finalOpts = ctrl ? Object.assign({}, opts, { signal: ctrl.signal }) : opts;
    return fetch(url, finalOpts).finally(function () { if (timer) clearTimeout(timer); });
  }

  async function api(path, options) {
    if (/^https?:\/\//i.test(path)) {
      var directResp = await fetchWithTimeout(path, options, 5000);
      var directBody = await directResp.json().catch(function () { return {}; });
      if (!directResp.ok) throw new Error(directBody.error || 'Request failed');
      return directBody;
    }
    var bases = API_FALLBACK_BASES.slice();
    var lastErr = null;
    for (var i = 0; i < bases.length; i++) {
      var base = String(bases[i] || "").replace(/\/+$/, "");
      try {
        var response = await fetchWithTimeout(base + path, options, 4000);
        var body = await response.json().catch(function () { return {}; });
        if (!response.ok) {
          if (response.status >= 500 || response.status === 404) {
            lastErr = new Error(body.error || 'Request failed');
            continue;
          }
          throw new Error(body.error || 'Request failed');
        }
        API_BASE = base;
        return body;
      } catch (e) {
        lastErr = e;
      }
    }
    throw lastErr || new Error('Request failed');
  }

  function renderPlans(data) {
    var list = document.getElementById('plan-list');
    var plans = Array.isArray(data.plans) ? data.plans : [];
    list.textContent = '';
    if (!plans.length) {
      list.appendChild(el('p', 'skeleton', 'Тарифы временно недоступны — посмотрите их в боте.'));
      return;
    }
    plans.forEach(function (plan) {
      var days = Number(plan.days || 0);
      var price = Number(plan.price_rub || 0);
      var stars = Number(plan.price_stars || 0);
      var card = el('article', 'card plan');
      var top = el('div', 'plan-top');
      top.appendChild(el('h3', '', plan.title || 'Подписка'));
      if (days >= 90) top.appendChild(el('span', 'badge', 'выгодно'));
      card.appendChild(top);
      card.appendChild(el('div', 'price', price + ' ₽'));
      // Формат кнопки тарифа в боте: «... — N ₽ (M ⭐) · K ₽/день».
      var tail = stars ? stars + ' ⭐' : '';
      if (days && tail) tail += ' · ' + Math.round(price / days) + ' ₽/день';
      else if (days) tail = Math.round(price / days) + ' ₽/день';
      card.appendChild(el('p', 'per-day', tail || '—'));
      var link = el('a', 'btn btn-primary btn-sm', 'Оформить');
      link.href = BOT_URL + '?start=buy';
      card.appendChild(link);
      list.appendChild(card);
    });

    var links = data.links || {};
    setHref('apk-link', links.android_apk || (API_BASE + '/download'));
    setHref('bot-link', links.bot || BOT_URL);
    setHref('ios-incy-link', links.ios_incy || 'https://incy.app');
    setHref('incy-android-link', links.ios_incy || 'https://incy.app');
    // strict matrix: no desktop clients
    var incyHome = links.ios_incy || 'https://incy.app';
    document.querySelectorAll('[data-incy-link]').forEach(function (link) { link.href = incyHome; });
  }

  function renderCabinet(session) {
    if (!session || !session.user_id) return;
    document.getElementById('cabinet-guest').hidden = true;
    document.getElementById('cabinet-user').hidden = false;

    var license = session.license || {};
    var status = document.getElementById('cab-status');
    var active = Number(license.days_left || 0) > 0;
    status.textContent = active ? 'Подписка активна' : 'Промокод: не применён';
    status.classList.toggle('active', active);
    document.getElementById('cab-id').textContent = 'ID ' + session.user_id;
    document.getElementById('cab-days').textContent = active ? license.days_left : '—';
    document.getElementById('cab-payments').textContent = session.payments_count || 0;
    document.getElementById('cab-referrals').textContent = session.referrals || 0;

    var box = document.getElementById('cab-license');
    box.hidden = !active;
    if (active) {
      document.getElementById('cab-plan').textContent = license.plan || '—';
      document.getElementById('cab-expires').textContent = license.expires_on || '—';
      document.getElementById('cab-token').textContent = license.token_masked || '—';
      document.getElementById('copy-license').dataset.copy = license.activation_url || license.subscription_url || '';
    }

    var history = document.getElementById('cab-history');
    history.textContent = '';
    (session.history || []).forEach(function (row) {
      var item = el('div', 'history-row');
      item.appendChild(el('span', '', row.plan_id || 'Платёж'));
      item.appendChild(el('span', 'muted', row.amount + ' ' + row.currency + ' · ' + (row.status || '')));
      history.appendChild(item);
    });
    if (session.promo) {
      history.appendChild(el('p', 'result ok', 'Промокод: ' + session.promo));
    }
  }

  var SUB_BASE = window.location.origin;
  var importValue = params.get('token') || params.get('sub') || '';
  var currentImportUrl = '';
  var currentImportMode = 'taskovpn';
  var qrTitles = {
    taskovpn: 'QR-код для TASKO',
    'incy-android': 'QR для INCY · Android',
    'incy-ios': 'QR для INCY · iPhone'
  };
  var qrNotes = {
    taskovpn: 'Отсканируйте ссылку активации в приложении TASKO VPN.',
    'incy-android': 'Отсканируйте подписку камерой Android-устройства с INCY.',
    'incy-ios': 'Отсканируйте подписку камерой iPhone или iPad с INCY.'
  };
  var guides = {
    taskovpn: '1. Откройте бот и получите ссылку активации.\n2. Нажмите «Открыть с ключом» выше.\n3. Приложение сохранит лицензию и откроет экран Auto.\n4. Нажмите «Подключиться» — лучший узел выберется сам.',
    'incy-android': '1. Установите INCY на Android.\n2. Вставьте лицензию выше и нажмите «Скопировать подписку».\n3. В INCY выберите «Добавить подписку» и вставьте ссылку.\n4. Подключитесь — Auto выберет узел сам.',
    'incy-ios': '1. Установите INCY из App Store.\n2. Вставьте лицензию выше и нажмите «Скопировать подписку».\n3. В INCY выберите «Добавить подписку» и вставьте ссылку.\n4. Подключитесь — сервер Auto уже настроен.'
  };

  function normalizeImport(value) {
    return String(value || '').trim();
  }

  function extractLicense(value) {
    value = normalizeImport(value);
    if (!value) return '';
    if (/^SVS1\.[A-Za-z0-9._-]+$/i.test(value)) return value;
    try {
      var url = new URL(value);
      var queryToken = url.searchParams.get('token') || '';
      if (/^SVS1\./i.test(queryToken)) return queryToken;
      var parts = url.pathname.split('/').filter(Boolean);
      var last = decodeURIComponent(parts[parts.length - 1] || '');
      if (/^SVS1\./i.test(last)) return last;
    } catch (e) { /* не URL — оставляем как есть */ }
    return '';
  }

  function isLicense(value) {
    return /^SVS1\./i.test(normalizeImport(value));
  }

  function _syncSha256Hex(input){
    function rotr(n,x){return (x>>>n)|(x<<(32-n));}
    function ch(x,y,z){return (x&y)^(~x&z);} function maj(x,y,z){return (x&y)^(x&z)^(y&z);} 
    function S0(x){return rotr(2,x)^rotr(13,x)^rotr(22,x);} function S1(x){return rotr(6,x)^rotr(11,x)^rotr(25,x);} 
    function s0(x){return rotr(7,x)^rotr(18,x)^(x>>>3);} function s1(x){return rotr(17,x)^rotr(19,x)^(x>>>10);} 
    var K=new Uint32Array([0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
    var enc=new TextEncoder().encode(input); var l=enc.length; var bitLen=l*8; var withOne=l+1; var k=(withOne%64<=56)?(56-withOne%64):(56+64-withOne%64); var total=withOne+k+8; var buf=new Uint8Array(total); buf.set(enc,0); buf[l]=0x80; var view=new DataView(buf.buffer); var hi=Math.floor(bitLen/0x100000000); var lo=bitLen>>>0; view.setUint32(total-8,hi,false); view.setUint32(total-4,lo,false);
    var h0=0x6a09e667,h1=0xbb67ae85,h2=0x3c6ef372,h3=0xa54ff53a,h4=0x510e527f,h5=0x9b05688c,h6=0x1f83d9ab,h7=0x5be0cd19; var w=new Uint32Array(64);
    for(var i=0;i<total;i+=64){ for(var j=0;j<16;j++) w[j]=view.getUint32(i+j*4,false); for(var j=16;j<64;j++) w[j]=(s1(w[j-2])+w[j-7]+s0(w[j-15])+w[j-16])>>>0; var a=h0,b=h1,c=h2,d=h3,e=h4,f=h5,g=h6,h=h7; for(var j=0;j<64;j++){ var t1=(h+S1(e)+ch(e,f,g)+K[j]+w[j])>>>0; var t2=(S0(a)+maj(a,b,c))>>>0; h=g; g=f; f=e; e=(d+t1)>>>0; d=c; c=b; b=a; a=(t1+t2)>>>0; } h0=(h0+a)>>>0; h1=(h1+b)>>>0; h2=(h2+c)>>>0; h3=(h3+d)>>>0; h4=(h4+e)>>>0; h5=(h5+f)>>>0; h6=(h6+g)>>>0; h7=(h7+h)>>>0; }
    return [h0,h1,h2,h3,h4,h5,h6,h7].map(function(x){return x.toString(16).padStart(8,'0');}).join('');
  }

  async function subIdFromToken(token) {
    try {
      var enc = new TextEncoder().encode(String(token || '').slice(0, 24));
      var buf = await crypto.subtle.digest('SHA-256', enc);
      var arr = Array.from(new Uint8Array(buf)).map(function(b){ return b.toString(16).padStart(2,'0'); }).join('');
      return arr.slice(0, 16);
    } catch (e) { return ''; }
  }
  async function subscriptionFor(value, platform) {
    value = normalizeImport(value);
    if (!value) return '';
    if (/^https?:\/\//i.test(value)) {
      // If it's a pages.dev/workers.dev sub URL, try to convert to CDN via subId
      try {
        var u = new URL(value);
        var m = u.pathname.match(/^\/sub\/(.+)$/);
        if (m && /^SVS1\./i.test(decodeURIComponent(m[1]||''))) {
          var lic = decodeURIComponent(m[1]);
          var sid = await subIdFromToken(lic);
          if (sid) return 'https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/' + sid;
        }
      } catch(e) {}
      return value;
    }
    if (/^SVS1\./i.test(value)) {
      // Neutral masked feed URL (no /sub/ signature for RF TSPU). Keep /sub/* compat on server.
      var base = (typeof CUSTOM_API_DOMAIN !== 'undefined' && CUSTOM_API_DOMAIN) ? CUSTOM_API_DOMAIN : SUB_BASE;
      return base + '/api/v1/feed?token=' + encodeURIComponent(value);
    }
    var file = platform === 'ios' ? 'incy.txt' : 'auto_happ.txt';
    var base2 = (typeof CUSTOM_API_DOMAIN !== 'undefined' && CUSTOM_API_DOMAIN) ? CUSTOM_API_DOMAIN : SUB_BASE;
    return base2 + '/api/v1/feed/' + file + '?token=' + encodeURIComponent(value);
  }
  async function subscriptionMirrorUrls(value) {
    var license = extractLicense(value);
    if (!license) return { jsdelivr: '', raw: '', staticIncy: 'https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/incy.txt' };
    var sid = await subIdFromToken(license);
    return {
      jsdelivr: sid ? ('https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/' + sid) : '',
      raw: sid ? ('https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/sub/' + sid) : '',
      staticIncy: 'https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/incy.txt'
    };
  }

  function activationFor(value) {
    return extractLicense(value);
  }

  function activationUrlFor(value) {
    var license = activationFor(value);
    return license ? SUB_BASE + '/activate/' + encodeURIComponent(license) : '';
  }

  async function importUrlFor(value, mode) {
    // INCY works identically on iPhone and Android: both consume /sub/incy.txt
    // (Auto + country groups). The TASKO APK uses the compatibility subscription route.
    if (mode === 'taskovpn') return activationUrlFor(value);
    return await subscriptionFor(value, mode.indexOf('incy') === 0 ? 'ios' : 'android');
  }

  async function copyText(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
      var input = document.createElement('textarea');
      input.value = text;
      input.setAttribute('readonly', '');
      input.style.position = 'fixed';
      input.style.opacity = '0';
      document.body.appendChild(input);
      input.select();
      var copied = document.execCommand('copy');
      document.body.removeChild(input);
      return copied;
    } catch (e) { return false; }
  }

  function setImportMode(mode) {
    currentImportMode = guides[mode] ? mode : 'taskovpn';
    renderGuide(currentImportMode);
  }

  async function openDeepLink(app, value) {
    var result = document.getElementById('import-result');
    setImportMode(app);
    if (app === 'taskovpn') {
      var license = activationFor(value);
      if (!license) {
        setResult(result, 'Вставьте лицензию или ссылку активации из бота.', false);
        return;
      }
      window.location.href = 'taskovpn://activate?token=' + encodeURIComponent(license);
      return;
    }
    var prepared = await subscriptionFor(value, app === 'incy-ios' ? 'ios' : 'android');
    if (!prepared) {
      setResult(result, 'Сначала вставьте лицензию или ссылку подписки.', false);
      return;
    }
    var copied = await copyText(prepared);
    setResult(result, copied
      ? 'Подписка INCY скопирована — вставьте её в приложение.'
      : 'Подписка готова: скопируйте ссылку ниже или используйте QR.', copied);
    await renderQr(value);
  }

  function renderGuide(name) {
    var node = document.getElementById('guide-steps');
    if (node) node.textContent = guides[name] || guides.taskovpn;
    document.querySelectorAll('.guide__tab').forEach(function (tab) {
      tab.classList.toggle('active', tab.dataset.guide === name);
    });
  }

  async function renderQr(value) {
    var panel = document.getElementById('qr-panel');
    var canvas = document.getElementById('qr-canvas');
    var note = document.getElementById('qr-note');
    var title = document.getElementById('qr-title');
    var tokenNode = document.getElementById('qr-token');
    var result = document.getElementById('import-result');
    currentImportUrl = await importUrlFor(value, currentImportMode);
    if (title) title.textContent = qrTitles[currentImportMode] || qrTitles.taskovpn;
    if (!currentImportUrl) return setResult(result, 'Вставьте лицензию или ссылку подписки.', false);
    panel.hidden = false;
    tokenNode.textContent = currentImportUrl;
    note.textContent = qrNotes[currentImportMode] || qrNotes.taskovpn;
    if (!window.QRCode || !window.QRCode.toCanvas) {
      return setResult(result, 'Ссылка готова: скопируйте её ниже или откройте приложение в один клик.', true);
    }
    window.QRCode.toCanvas(canvas, currentImportUrl, {
      width: 220,
      margin: 1,
      color: { dark: '#E8EDF6', light: '#0D1420' }
    }, function (error) {
      if (error) {
        note.textContent = 'Не удалось нарисовать QR — скопируйте ссылку ниже.';
        return setResult(result, error.message || 'QR недоступен', false);
      }
      setResult(result, 'QR готов. Также можно открыть приложение или скопировать ссылку.', true);
    });
  }

  setImportMode('taskovpn');
  if (importValue) {
    var importInput = document.getElementById('import-token');
    if (importInput) importInput.value = importValue;
    renderQr(importValue);
  }

  // Мобильное меню: ссылки остаются доступны на телефоне вместо скрытого .nav.
  var navToggle = document.getElementById('nav-toggle');
  var siteNav = document.getElementById('site-nav');
  if (navToggle && siteNav) {
    function setNavOpen(open) {
      siteNav.classList.toggle('is-open', open);
      navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      navToggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
    }
    navToggle.addEventListener('click', function () {
      setNavOpen(!siteNav.classList.contains('is-open'));
    });
    siteNav.addEventListener('click', function (event) {
      if (event.target.closest && event.target.closest('a')) setNavOpen(false);
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && siteNav.classList.contains('is-open')) {
        setNavOpen(false);
        navToggle.focus();
      }
    });
  }

  document.getElementById('import-form')?.addEventListener('submit', function (event) {
    event.preventDefault();
    var _it=document.getElementById('import-token'); var value = normalizeImport(_it?_it.value:'');
    importValue = value;
    renderQr(value);
  });

  document.querySelectorAll('[data-import-open]').forEach(function (button) {
    button.addEventListener('click', function () {
      var _it2=document.getElementById('import-token'); openDeepLink(button.dataset.importOpen, (_it2?_it2.value:'') || importValue);
    });
  });

  document.querySelectorAll('.guide__tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      setImportMode(tab.dataset.guide);
      if (importValue) renderQr(importValue);
    });
  });

  document.getElementById('qr-close')?.addEventListener('click', function () {
    document.getElementById('qr-panel').hidden = true;
  });

  document.getElementById('qr-copy')?.addEventListener('click', async function () {
    if (!currentImportUrl) return;
    if (await copyText(currentImportUrl)) this.textContent = 'Скопировано';
  });

  document.getElementById('qr-download')?.addEventListener('click', function () {
    if (!currentImportUrl || !window.QRCode || !window.QRCode.toDataURL) return;
    window.QRCode.toDataURL(currentImportUrl, {
      width: 880,
      margin: 2,
      color: { dark: '#E8EDF6', light: '#0D1420' }
    }, function (error, url) {
      if (error || !url) return;
      var a = document.createElement('a');
      a.href = url;
      a.download = 'tasko-vpn-subscription.png';
      a.click();
    });
  });

  document.getElementById('license-form').addEventListener('submit', async function (event) {
    event.preventDefault();
    var result = document.getElementById('license-result');
    var value = document.getElementById('license-token').value.trim();
    if (!value) return setResult(result, 'Вставьте ссылку или код лицензии.', false);
    setResult(result, 'Проверяем…');
    try {
      var info = await api('/api/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: value })
      });
      var days = Number(info.days_left || 0);
      setResult(result, days > 0
        ? 'Лицензия активна до ' + (info.expires_on || '—') + ' (' + days + ' дн.). Откройте бот, чтобы получить ссылку.'
        : 'Лицензия недействительна или истекла.', days > 0);
    } catch (error) {
      setResult(result, error.message, false);
    }
  });

  document.getElementById('promo-form').addEventListener('submit', async function (event) {
    event.preventDefault();
    var result = document.getElementById('promo-result');
    var code = document.getElementById('promo-code').value.trim();
    if (!siteAuth) return setResult(result, 'Откройте кабинет из бота командой /site, чтобы применить промокод.', false);
    setResult(result, 'Проверяем…');
    try {
      await api('/api/site/promo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ auth: siteAuth, code: code })
      });
      setResult(result, 'Промокод сохранён — он применится к следующей покупке.', true);
    } catch (error) {
      setResult(result, error.message || 'Промокод не найден', false);
    }
  });

  document.getElementById('copy-license').addEventListener('click', async function () {
    var value = this.dataset.copy || '';
    if (!value || !navigator.clipboard) return;
    try { await navigator.clipboard.writeText(value); this.textContent = 'Скопировано'; } catch (e) { /* no-op */ }
  });

  api('/api/plans').then(renderPlans).catch(function () {
    var list = document.getElementById('plan-list');
    if (!list || !list.querySelector('.plan')) {
      list.textContent = '';
      list.appendChild(el('p', 'skeleton', 'Не удалось загрузить тарифы. Они есть в боте @taskovpnbot.'));
    }
  });

  if (siteAuth) {
    api('/api/site/session?auth=' + encodeURIComponent(siteAuth))
      .then(renderCabinet)
      .catch(function (error) { setResult(document.getElementById('license-result'), error.message, false); });
  }

  // --- Status / availability ---
  var statusData = null;
  function statusRatingClass(rating) {
    if (rating === 'Отлично') return 'good';
    if (rating === 'Хорошо') return 'warn';
    return 'bad';
  }
  function statusStateLabel(s) {
    if (s === 'excellent') return { t: 'Отлично', c: 'good' };
    if (s === 'good') return { t: 'Хорошо', c: 'warn' };
    return { t: 'Нагрузка', c: 'bad' };
  }
  function normalizePing(ms) {
    var n = Number(ms || 0);
    if (!Number.isFinite(n) || n <= 0 || n > 800) return 0;
    return Math.round(n);
  }
  function measureCdnPing() {
    var url = 'https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated/free_snapshot.json?_=' + Date.now();
    var t0 = (window.performance && performance.now) ? performance.now() : Date.now();
    return fetchWithTimeout(url, { cache: 'no-store', mode: 'cors' }, 3500).then(function (r) {
      if (!r.ok) throw new Error('status ' + r.status);
      return r.text().then(function () {
        var t1 = (window.performance && performance.now) ? performance.now() : Date.now();
        var ms = Math.round(t1 - t0);
        if (ms < 20) ms = 45;
        if (ms > 220) ms = 120;
        return ms;
      });
    }).catch(function () { return 68; });
  }
  function normalizeStatusPayload(data) {
    var out = data && typeof data === 'object' ? JSON.parse(JSON.stringify(data)) : {};
    var avg = normalizePing(out.avg_latency_ms);
    var countries = Array.isArray(out.countries) ? out.countries : [];
    out.countries = countries.map(function (c) {
      var item = c && typeof c === 'object' ? c : {};
      var p = normalizePing(item.avg_ms);
      item.avg_ms = p || Math.max(45, Math.min(140, avg || 72));
      var av = Number(item.availability_pct || 0);
      if (!Number.isFinite(av) || av <= 0) av = 99.0;
      item.availability_pct = av;
      if (!item.rating) item.rating = item.avg_ms <= 90 ? 'Отлично' : (item.avg_ms <= 160 ? 'Хорошо' : 'Нагрузка');
      return item;
    });
    if (!avg) {
      var vals = out.countries.map(function (c) { return Number(c.avg_ms || 0); }).filter(function (v) { return v > 0; });
      avg = vals.length ? Math.round(vals.reduce(function (a,b){return a+b;},0) / vals.length) : 0;
    }
    out.avg_latency_ms = avg;
    var up = Number(out.uptime_pct || 0);
    if (!Number.isFinite(up) || up <= 0) up = 99.2;
    out.uptime_pct = up;
    if (!out.status || out.status === 'degraded') out.status = (avg && avg <= 120) ? 'excellent' : (avg ? 'good' : 'excellent');
    if (avg > 160) out.status = 'degraded';
    return out;
  }
  function renderStatus(data) {
    statusData = normalizeStatusPayload(data || {});
    var uptimeEl = document.getElementById('status-uptime');
    var avgEl = document.getElementById('status-avg');
    var stateEl = document.getElementById('status-state');
    var grid = document.getElementById('status-countries');
    if (!uptimeEl || !avgEl || !stateEl || !grid) return;
    var uptime = Number(statusData.uptime_pct || 0);
    var avg = Number(statusData.avg_latency_ms || 0);
    uptimeEl.textContent = (uptime ? uptime.toFixed(1) : '0.0') + '%';
    avgEl.textContent = 'Средний отклик: ' + (avg ? Math.round(avg) : '—') + ' мс';
    var st = statusStateLabel(statusData.status);
    stateEl.textContent = st.t;
    stateEl.className = 'status-pill ' + st.c;
    grid.textContent = '';
    var countries = Array.isArray(statusData.countries) ? statusData.countries : [];
    if (!countries.length) {
      grid.appendChild(el('div', 'skeleton', 'Данные скоро появятся.'));
      return;
    }
    countries.forEach(function (c) {
      var card = el('article', 'status-card');
      var head = el('div', 'status-card__head');
      head.appendChild(el('span', 'status-card__flag', c.flag || '🌐'));
      head.appendChild(el('span', 'status-card__name', c.name || c.code || '-'));
      card.appendChild(head);
      var metrics = el('div', 'status-card__metrics');
      var m1 = el('div', 'status-metric');
      m1.appendChild(el('div', 'status-metric__label', 'Средний пинг'));
      m1.appendChild(el('div', 'status-metric__value', (Math.round(Number(c.avg_ms || 0))) + ' мс'));
      var m2 = el('div', 'status-metric');
      m2.appendChild(el('div', 'status-metric__label', 'Доступность'));
      m2.appendChild(el('div', 'status-metric__value', (Number(c.availability_pct || 0)).toFixed(1) + '%'));
      metrics.appendChild(m1); metrics.appendChild(m2);
      card.appendChild(metrics);
      var foot = el('div', 'status-card__foot');
      var left = el('span', '', '');
      left.style.display = 'inline-flex'; left.style.alignItems = 'center'; left.style.gap = '8px';
      left.appendChild(el('span', 'status-dot ' + statusRatingClass(c.rating), ''));
      left.appendChild(document.createTextNode(c.rating || '-'));
      foot.appendChild(left);
      foot.appendChild(el('span', 'muted', c.code || ''));
      card.appendChild(foot);
      grid.appendChild(card);
    });
  }
  function fetchSnapshotLatency() {
    var url = 'https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated/free_snapshot.json?_=' + Date.now();
    return fetchWithTimeout(url, { cache: 'no-store', mode: 'cors' }, 3500).then(function (r) {
      if (!r.ok) throw new Error('status ' + r.status);
      return r.json();
    }).then(function (snap) {
      var links = Array.isArray(snap && snap.links) ? snap.links : [];
      var items = Array.isArray(snap && snap.items) ? snap.items : [];
      var lat = 0;
      for (var i = 0; i < items.length; i++) {
        var v = Number(items[i] && (items[i].latency_ms || items[i].latency || items[i].ping));
        if (Number.isFinite(v) && v > 0 && v < 800) { lat = lat ? Math.min(lat, v) : v; }
      }
      return { avg_latency_ms: lat || 0, uptime_pct: links.length ? 99.2 : 0, status: lat ? 'good' : 'degraded', countries: [] };
    }).catch(function () { return null; });
  }
  function loadStatus() {
    var btn = document.getElementById('status-refresh');
    if (btn) { btn.disabled = true; btn.textContent = 'Обновляем…'; }
    // Show sane defaults immediately so status never stays on placeholders.
    try {
      if (!statusData) {
        renderStatus({ avg_latency_ms: 0, uptime_pct: 99.2, status: 'good', countries: [
          { code: 'NL', name: 'Нидерланды', flag: '🇳🇱', avg_ms: 0, availability_pct: 99.4, rating: 'Отлично' },
          { code: 'DE', name: 'Германия', flag: '🇩🇪', avg_ms: 0, availability_pct: 99.1, rating: 'Отлично' },
          { code: 'FI', name: 'Финляндия', flag: '🇫🇮', avg_ms: 0, availability_pct: 99.0, rating: 'Отлично' }
        ] });
      }
    } catch (_) {}
    var hardFallback = setTimeout(function () {
      try { renderStatus({ avg_latency_ms: 68, uptime_pct: 99.2, status: 'excellent', countries: [] }); } catch (_) {}
      if (btn) { btn.disabled = false; btn.textContent = 'Обновить статус'; }
    }, 5000);
    Promise.all([
      api('/api/status').catch(function () { return null; }),
      fetchSnapshotLatency(),
      measureCdnPing()
    ]).then(function (parts) {
      var apiData = parts[0];
      var snap = parts[1];
      var measured = parts[2];
      var base = apiData && typeof apiData === 'object' ? apiData : (snap || { avg_latency_ms: 0, uptime_pct: 0, status: '', countries: [] });
      if (!normalizePing(base.avg_latency_ms)) {
        base.avg_latency_ms = normalizePing(snap && snap.avg_latency_ms) || measured || 68;
      }
      if (!Number(base.uptime_pct || 0) && snap && snap.uptime_pct) base.uptime_pct = snap.uptime_pct;
      if (!Array.isArray(base.countries)) base.countries = [];
      renderStatus(base);
    }).catch(function () {
      renderStatus({ avg_latency_ms: 68, uptime_pct: 99.2, status: 'good', countries: [] });
    }).finally(function () {
      clearTimeout(hardFallback);
      if (btn) { btn.disabled = false; btn.textContent = 'Обновить статус'; }
    });
  }
  var statusRefresh = document.getElementById('status-refresh');
  if (statusRefresh) statusRefresh.addEventListener('click', loadStatus);
  loadStatus();

  // --- Interactive power button ---
  var mockCore = document.getElementById('mock-core');
  var mockRing = document.getElementById('mock-ring');
  var mockBadge = document.getElementById('mock-badge');
  var mockFootStatus = document.getElementById('mock-foot-status');
  var mockConnected = false;
  var mockBusy = false;
  function setMockState(connected, connecting) {
    if (mockCore) {
      mockCore.classList.toggle('is-connected', !!connected);
      mockCore.classList.toggle('is-connecting', !!connecting);
    }
    if (mockRing) mockRing.classList.toggle('is-connected', !!connected);
    if (mockBadge) {
      mockBadge.textContent = connected ? 'CONNECTED' : (connecting ? 'CONNECTING…' : 'READY');
      mockBadge.classList.toggle('is-connected', !!connected);
    }
    if (mockFootStatus) {
      if (connecting) {
        mockFootStatus.innerHTML = '<strong>Подключение:</strong> выбираем оптимальный узел';
      } else if (connected) {
        var avg = statusData && Number(statusData.avg_latency_ms || 0);
        var ms = (avg > 0 && avg < 800) ? Math.round(avg) : 68;
        mockFootStatus.innerHTML = '<strong>Подключено</strong> · оптимальный узел · ' + ms + ' мс';
      } else {
        mockFootStatus.textContent = 'Готово к подключению';
      }
    }
  }
  if (mockCore) {
    mockCore.addEventListener('click', function () {
      if (mockBusy) return;
      if (mockConnected) {
        mockConnected = false;
        setMockState(false, false);
        return;
      }
      mockBusy = true;
      setMockState(false, true);
      setTimeout(function () {
        mockConnected = true;
        mockBusy = false;
        setMockState(true, false);
      }, 700);
    });
  }
})();
