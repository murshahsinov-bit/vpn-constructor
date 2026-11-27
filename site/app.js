(function () {
  'use strict';

  var BOT_URL = 'https://t.me/taskovpnbot';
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

  async function api(path, options) {
    var response = await fetch(path, options);
    var body = await response.json().catch(function () { return {}; });
    if (!response.ok) throw new Error(body.error || 'Не удалось выполнить запрос');
    return body;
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
      var tail = stars ? ' · ' + stars + ' ⭐' : '';
      card.appendChild(el('p', 'per-day', days ? Math.round(price / days) + ' ₽/день' + tail : tail));
      var link = el('a', 'btn btn-primary btn-sm', 'Оформить');
      link.href = BOT_URL + '?start=buy';
      card.appendChild(link);
      list.appendChild(card);
    });
    var links = data.links || {};
    if (links.ios_incy) document.getElementById('ios-link').href = links.ios_incy;
  }

  function renderCabinet(session) {
    if (!session || !session.user_id) return;
    document.getElementById('cabinet-guest').hidden = true;
    document.getElementById('cabinet-user').hidden = false;

    var license = session.license || {};
    var status = document.getElementById('cab-status');
    var active = Number(license.days_left || 0) > 0;
    status.textContent = active ? 'Подписка активна' : 'Подписки нет';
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

  function renderFree(data) {
    var status = document.getElementById('free-status');
    var meta = document.getElementById('free-meta');
    var count = Number(data.count || 0);
    status.textContent = count
      ? 'Доступно ' + count + ' публичных узлов. Список обновляется раз в 15 минут.'
      : 'Собираем список из открытых источников… первое обновление занимает до минуты.';
    var sources = document.getElementById('free-sources');
    var total = Number(data.source_count || 0);
    var ok = Number(data.source_ok || 0);
    sources.textContent = total
      ? 'Источников: ' + total + ', доступно сейчас: ' + ok + '. Все найденные списки собраны в одну подписку.'
      : '';
    meta.textContent = '';
    Object.keys(data.protocols || {}).forEach(function (key) {
      meta.appendChild(el('span', 'badge', key + ' · ' + data.protocols[key]));
    });
    if (data.stale) meta.appendChild(el('span', 'badge', 'кэш'));
    var link = data.subscription_url || '/sub/free.txt';
    document.getElementById('free-import').href = link;
    document.getElementById('copy-free').dataset.copy = new URL(link, location.href).href;
  }

  document.getElementById('copy-free').addEventListener('click', async function () {
    var value = this.dataset.copy || '';
    if (!value || !navigator.clipboard) return;
    try { await navigator.clipboard.writeText(value); this.textContent = 'Скопировано'; } catch (e) { /* no-op */ }
  });

  function loadFree(attempt) {
    api('/api/free-nodes').then(function (data) {
      renderFree(data);
      if (!Number(data.count || 0) && attempt < 3) {
        setTimeout(function () { loadFree(attempt + 1); }, 12000);
      }
    }).catch(function () {
      document.getElementById('free-status').textContent = 'Не удалось загрузить список публичных узлов.';
    });
  }
  loadFree(0);

  api('/api/plans').then(renderPlans).catch(function () {
    document.getElementById('plan-list').textContent = '';
    document.getElementById('plan-list').appendChild(el('p', 'skeleton', 'Не удалось загрузить тарифы. Они есть в боте @taskovpnbot.'));
  });

  if (siteAuth) {
    api('/api/site/session?auth=' + encodeURIComponent(siteAuth))
      .then(renderCabinet)
      .catch(function (error) { setResult(document.getElementById('license-result'), error.message, false); });
  }
})();
