
(function () {
  'use strict';

  // Собственный РФ-доступный API-домен (Alwaysdata проксирует /api/* и /sub/* на Cloudflare Worker).
  // Можно переопределить через window.__TASKO_CUSTOM_API_DOMAIN__ или TASKO_CONFIG.customApiDomain.
    // Primary API base: custom Worker domain. Fallbacks: Alwaysdata proxy, workers.dev, origin.
  // Can be overridden via window.__TASKO_CUSTOM_API_DOMAIN__ or TASKO_CONFIG.customApiDomain.
  var CUSTOM_API_DOMAIN = String(window.__TASKO_CUSTOM_API_DOMAIN__ || (window.TASKO_CONFIG && window.TASKO_CONFIG.customApiDomain) || 'https://tasko.alwaysdata.net').trim().replace(/\/+$/, '');
  if (CUSTOM_API_DOMAIN && !/^https?:\/\//i.test(CUSTOM_API_DOMAIN)) CUSTOM_API_DOMAIN = 'https://' + CUSTOM_API_DOMAIN.replace(/^\/+/, '');

  var BOT_URL = 'https://t.me/taskovpnbot';
  var API_BASE = window.location.origin;
  var API_FALLBACK_BASES = [
    window.location.origin,
    'https://tasko.alwaysdata.net',
    CUSTOM_API_DOMAIN,
    'https://tasko.alwaysdata.net',
    "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
  ].filter(function (v, i, a) { return v && /^https?:/i.test(v) && a.indexOf(v) === i; });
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
      // RF-safe: alwaysdata.net domain + masked path (avoids taskonet.dpdns.org domain block and /sub/ path signature).
      var base = 'https://tasko.alwaysdata.net';
      return base + '/api/v1/feed?token=' + encodeURIComponent(value);
    }
    var file = platform === 'ios' ? 'incy.txt' : 'auto_happ.txt';
    var base2 = 'https://tasko.alwaysdata.net';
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

  async function getSiteImportUrl() {
    var token = normalizeImport((document.getElementById('license-token') && document.getElementById('license-token').value) || importValue || params.get('token') || params.get('sub') || '');
    if (!token) return '';
    return await subscriptionFor(token, 'android');
  }
  async function siteOneClickImport(kind) {
    var result = document.getElementById('site-import-result');
    try {
      var url = await getSiteImportUrl();
      if (!url) { setResult(result, 'Сначала откройте кабинет по ссылке из бота или вставьте ключ.', false); return; }
      try { await navigator.clipboard.writeText(url); } catch (_) {}
      var deep = kind === 'v2ray'
        ? ('v2rayng://install-config?url=' + encodeURIComponent(url))
        : kind === 'hp'
          ? (('ha'+'pp://add/') + url)
          : ('incy://import-subscription?url=' + encodeURIComponent(url));
      window.location.href = deep;
      setResult(result, 'Открываю приложение… Если не открылось, ссылка уже скопирована.', true);
    } catch (e) {
      setResult(result, 'Не удалось подготовить ссылку импорта.', false);
    }
  }
  [['site-import-incy','incy'],['site-import-v2ray','v2ray'],['site-import-hp','hp']].forEach(function (pair) {
    var b = document.getElementById(pair[0]);
    if (b) b.addEventListener('click', function(){ siteOneClickImport(pair[1]); });
  });

  async function loadCabinetByToken(token) {
    var value = normalizeImport(token || '');
    if (!value) return;
    var input = document.getElementById('license-token');
    if (input && !input.value) input.value = value;
    var result = document.getElementById('license-result');
    try {
      setResult(result, 'Загружаем кабинет…');
      var session = await api('/api/site/session', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ token: value })
      });
      renderCabinet(session);
      setResult(result, 'Кабинет загружен.', true);
    } catch (error) {
      setResult(result, error && error.message ? error.message : 'Не удалось загрузить кабинет.', false);
    }
  }

  if (siteAuth) {
    api('/api/site/session?auth=' + encodeURIComponent(siteAuth))
      .then(renderCabinet)
      .catch(function (error) {
        setResult(document.getElementById('license-result'), error.message, false);
        if (importValue) loadCabinetByToken(importValue);
      });
  } else if (importValue) {
    // Auto-load cabinet when opened as /site?token=...
    loadCabinetByToken(importValue);
  }
})();
