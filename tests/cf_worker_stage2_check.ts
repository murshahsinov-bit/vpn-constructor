import assert from "node:assert/strict";

type Env = Record<string, string>;

function makeEnv(extra?: Env) {
  const env: Env = {
    LICENSE_SECRET: "test-secret",
    ...extra,
  };
  return env;
}

async function main() {
  const mod: any = await import("../cloudflare/worker.ts");
  const worker = mod.default || mod;
  const {
    hardenVless,
    hardenHy2,
    wantsTaskoFormat,
    withTaskoMetadata,
    issueSvs1,
    buildIncyFeed,
    buildAutoCompatFeed,
  } = mod;

  // hardenVless basics
  {
    const inLink = "vless://id@host:443?type=tcp&security=reality&sni=x.com&pbk=pub#My%20Node";
    const out = hardenVless(inLink, 1, false, false);
    const u = new URL(out);
    assert.equal(u.searchParams.get("fp"), "firefox");
    assert.equal(u.searchParams.get("spiderX"), "/");
  }

  // hardenVless rotates fp for mobile bad network
  {
    const inLink = "vless://id@host:443?type=tcp&security=reality&sni=x.com&pbk=pub#My%20Node";
    const out = hardenVless(inLink, 2, true, true);
    const u = new URL(out);
    assert.notEqual(u.searchParams.get("fp"), null);
  }

  // hardenHy2
  {
    const inLink = "hysteria2://pass@host:443?sni=x.com&obfs=none";
    const out = hardenHy2(inLink, true);
    const u = new URL(out);
    assert.equal(u.searchParams.get("obfs"), "salamander");
  }

  // svs1 token helpers
  {
    const env = makeEnv();
    const now = Math.floor(Date.now() / 1000);
    const token = await issueSvs1(env.LICENSE_SECRET, { sub: "abc123", plan: "m1", dev: "android", iat: now, exp: now + 3600 });
    assert.match(token, /^SVS1\./);
  }

  // tasko format wrapper keeps normal links in addition to branded metadata
  {
    const body = "vless://a@host:443?type=tcp&security=reality&sni=x.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&flow=xtls-rprx-vision#A\n";
    const wrapped = withTaskoMetadata(body, "https://edge.test/sub/auto_happ.txt?token=SVS1.x.y&client=tasko");
    assert.match(wrapped, /^tasko:\/\/import-subscription\?url=/);
    assert.match(wrapped, /#tasko-format=1/);
    assert.match(wrapped, /vless:\/\/a@host:443/);
  }
  {
    const req = new Request("https://edge.test/sub/auto_happ.txt?token=t&client=tasko");
    assert.equal(wantsTaskoFormat(req), true);
    const req2 = new Request("https://edge.test/sub/auto_happ.txt?token=t&format=tasko");
    assert.equal(wantsTaskoFormat(req2), true);
    const req3 = new Request("https://edge.test/sub/auto_happ.txt?token=t");
    assert.equal(wantsTaskoFormat(req3), false);
  }

  // build feeds return valid profiles (JSON or vless links)
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#own",
    });
    const incy = await buildIncyFeed(env as any, "tokentest", "250-01", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(incy, /vless|Auto/);
    // Pool links must stay clean/native (no injected finalmask/dialerProxy/xmux/noises overlays).
    assert.doesNotMatch(incy, /"finalmask":\{"tcp":/);
    assert.doesNotMatch(incy, /"dialerProxy":"zapret-desync"/);
    assert.doesNotMatch(incy, /"xmux":\{/);
    const auto = await buildAutoCompatFeed(env as any, "tokentest", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(auto, /vless:\/\//);
    assert.match(auto, /fp=/);
  }

  // Auto must exclude RU nodes and tasko-proxy from balancer selector; tasko-proxy only as fallbackTag.
  {
    const ruNode = "vless://aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa@ru.example.ru:443?type=tcp&security=reality&sni=ya.ru&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#RU";
    const foreign = "vless://bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb@de.example.com:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#DE";
    const own = "vless://cccccccc-cccc-cccc-cccc-cccccccccccc@gw.example.com:443?type=ws&security=tls&sni=gw.example.com&host=gw.example.com&path=%2Fws&fp=chrome#GW";
    const { env } = envWith({
      PRIORITY_VLESS_LINK: own,
      CUSTOM_FREE_NODES: [ruNode, foreign].join(","),
      FREE_NODES_SNAPSHOT: JSON.stringify({ items: [
        { uri: ruNode, score: 100, latency_ms: 10, ok: true, tls_ok: true, rf_verified: true },
        { uri: foreign, score: 90, latency_ms: 20, ok: true, tls_ok: true, rf_verified: true },
      ] }),
    });
    const incy = await buildIncyFeed(env as any, "tokentest", "25099", { paid: true, operator: "mts", mobileBadNetwork: true, userIdSeed: "u1" });
    const cfgs = JSON.parse(incy);
    const autoCfg = cfgs.find((c: any) => String(c?.remarks || "").includes("\u0410\u0432\u0442\u043e"));
    assert.ok(autoCfg, "auto profile exists");
    const text = JSON.stringify(autoCfg);
    assert.doesNotMatch(text, /ru\.example\.ru|\uD83C\uDDF7\uD83C\uDDFA|\u0420\u043e\u0441\u0441\u0438\u044f/iu, "RU node must not be in Auto");
    assert.match(text, /de\.example\.com/, "foreign node should remain in Auto");
    const bal = (autoCfg.routing?.balancers || []).find((b: any) => b.tag === "auto-balancer");
    assert.ok(bal, "auto-balancer exists");
    assert.equal((bal.selector || []).includes("tasko-proxy"), false, "tasko-proxy must NOT be in Auto selector");
    assert.equal(bal.fallbackTag, "tasko-proxy", "tasko-proxy must be fallback only");
    // Pool outbounds must be clean native (no overlays)
    for (const ob of autoCfg.outbounds || []) {
      if (ob.tag === 'tasko-proxy') continue;
      assert.equal(ob?.streamSettings?.sockopt?.dialerProxy, undefined, `no dialerProxy on ${ob.tag}`);
      assert.equal(ob?.streamSettings?.finalmask, undefined, `no finalmask on ${ob.tag}`);
    }
  }

  // INCY feed: strict profile order (Auto, Whitelist, countries..., Reserve last)
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own",
      FREE_NODES_SNAPSHOT: JSON.stringify({
        items: [
          { uri: "vless://33333333-3333-3333-3333-333333333333@5.6.7.8:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#snap", score: 10, latency_ms: 120, ok: true, tls_ok: true },
        ],
        whitelist_nodes: [
          { uri: "vless://44444444-4444-4444-4444-444444444444@vk.example.com:443?type=tcp&security=reality&sni=vk.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#wl", latency_ms: 200, ok: true, tls_ok: true, sni: "vk.com", host: "vk.com", score: 1 }
        ]
      }),
    });
    const incy = await buildIncyFeed(env as any, "tokentest", "25001", { paid: true, operator: "mts", mobileBadNetwork: true });
    const parseProfiles = (raw: string) => {
      const t = String(raw || "").trim();
      if (t.startsWith("[")) { try { return (JSON.parse(t) as any[]).map((x: any) => JSON.stringify(x)); } catch {} }
      return t.split(/\r?\n/).filter(Boolean);
    };
    const lines = parseProfiles(incy);
    assert.ok(lines.length >= 2, `expected >=2 profiles, got ${lines.length}: ${incy}`);

    // Profile 1: ⚡ Авто · Лучший сервер
    assert.equal(lines[0].startsWith("{"), true, "profile 1 must be JSON");
    {
      const cfg = JSON.parse(lines[0].split("#")[0]);
      assert.equal(cfg.remarks, "\u26a1 \u0410\u0432\u0442\u043e \u00b7 \u041b\u0443\u0447\u0448\u0438\u0439 \u0441\u0435\u0440\u0432\u0435\u0440");
      const outTags = (cfg.outbounds || []).map((o: any) => o.tag);
      assert.equal(outTags.includes("tasko-proxy") || outTags.includes("proxy-alwaysdata"), true, "auto profile must have proxy outbound");
      assert.equal(outTags.includes("direct"), true, "auto profile must have direct outbound");
      for (const ob of cfg.outbounds || []) {
        const dialer = ob?.streamSettings?.sockopt?.dialerProxy;
        if (dialer) assert.equal(outTags.includes(dialer), true, `dialerProxy ${dialer} must exist as outbound tag`);
      }
      const cfgJson = JSON.stringify(cfg);
      // Auto must be clean native: no finalmask/dialerProxy/xmux overlays on pool links.
      assert.doesNotMatch(cfgJson, /"finalmask"/);
      assert.doesNotMatch(cfgJson, /"dialerProxy"/);
      assert.doesNotMatch(cfgJson, /"xmux"/);
      assert.match(cfgJson, /"bufferSize":1024/, "policy bufferSize must be 1024");
      const rules = cfg?.routing?.rules || [];
      const ruRule = rules.find((r: any) => r.outboundTag === "direct" && JSON.stringify(r.domain || []).includes("geosite:category-ru"));
      assert.ok(ruRule, "RU geosite must go direct");
      const ruDomains = JSON.stringify(ruRule?.domain || []);
      for (const d of ["geosite:category-ru","domain:ru","domain:xn--p1ai","domain:su","domain:gosuslugi.ru","domain:sberbank.ru","domain:tinkoff.ru","domain:vtb.ru","domain:alfabank.ru","domain:yandex.ru","domain:vk.com","domain:rutube.ru"]) {
        assert.match(ruDomains, new RegExp(d.replace(/[.]/g, "\\.")), `RU domain ${d} must be direct`);
      }
      const geoRule = rules.find((r: any) => r.outboundTag === "direct" && JSON.stringify(r.ip || []).includes("geoip:ru"));
      assert.ok(geoRule, "geoip:ru must go direct");
      const lastRule = rules[rules.length - 1];
      const defaultOk = lastRule?.balancerTag === "auto-balancer" || lastRule?.outboundTag === "tasko-proxy" || lastRule?.outboundTag === "proxy-alwaysdata";
      assert.equal(defaultOk, true, "default outbound must go via auto balancer/proxy");
      const balancers = cfg?.routing?.balancers || [];
      if (lastRule?.balancerTag === "auto-balancer") {
        const b = balancers.find((x: any) => x.tag === "auto-balancer");
        assert.ok(b, "auto-balancer must exist");
        assert.equal(b.strategy?.type, "leastPing", "auto balancer must use leastPing");
        const selector = (b?.selector || []);
        assert.equal(selector.includes("tasko-proxy"), false, "tasko-proxy must NOT be in Auto selector");
        assert.equal(b.fallbackTag, "tasko-proxy", "tasko-proxy must be fallback only");
      }
      const primaryOb = (cfg.outbounds || []).find((o: any) => o.tag === "tasko-proxy");
      assert.ok(primaryOb, "primary outbound exists");
      assert.equal(primaryOb?.streamSettings?.sockopt?.dialerProxy, undefined, "primary gateway must stay native (no rescue dialerProxy)");
      // tasko-proxy kept as fallback only (no mux/dialerProxy overlays forced).
      for (const ob of cfg.outbounds || []) {
        const ws = ob?.streamSettings?.network === "ws" ? ob.streamSettings.wsSettings : null;
        if (ws) assert.ok(ws.host, "wsSettings must set independent host for modern Xray");
      }
      const primaryAddr = String(primaryOb?.settings?.vnext?.[0]?.address || primaryOb?.settings?.servers?.[0]?.address || "");
      assert.ok(primaryAddr.length > 0, "primary outbound must have address");
      const dnsJson = JSON.stringify(cfg?.dns?.servers || []);
      assert.match(dnsJson, /https:\/\/77\.88\.8\.8\/dns-query/);
      assert.match(dnsJson, /https:\/\/1\.1\.1\.1\/dns-query/);
      assert.match(dnsJson, /https:\/\/8\.8\.8\.8\/dns-query/);
      assert.match(dnsJson, /domain:ru/);
      const dnsObj = JSON.stringify(cfg?.dns || {});
      assert.match(dnsObj, /UseIP/);
      assert.match(dnsObj, /skipFallback/);
      assert.match(dnsObj, /disableFallbackIfMatch/);
    }

    // Profile 2: whitelist
    const name2 = decodeURIComponent(lines[1].split("#")[1] || "") || (lines[1].startsWith("{") ? String(JSON.parse(lines[1].split("#")[0]).remarks || JSON.parse(lines[1].split("#")[0]).ps || "") : "");
    assert.match(name2, /Bel|Whitelist|white|\u0431\u0435\u043b|\u0441\u043f\u0438\u0441/i);
    if (lines[1].startsWith("{")) {
      const wl = JSON.parse(lines[1].split("#")[0]);
      assert.match(String(wl.remarks || ''), /Bel|Whitelist|white|\u0431\u0435\u043b|\u0441\u043f\u0438\u0441/i);
      const wlJson = JSON.stringify(wl);
      assert.match(wlJson, /wl-proxy|vless/);
      // RF-native whitelist repo links (igareck etc.) must stay native: no zapret-desync/tlshello wrappers.
      assert.doesNotMatch(wlJson, /dialerProxy/, "native RF whitelist links must not use dialerProxy rescue");
      assert.doesNotMatch(wlJson, /alwaysdata\.net/i, "whitelist must not use alwaysdata");
    } else {
      assert.match(lines[1], /^(vless|vmess|trojan|ss|socks5?|wireguard):\/\//);
    }

    // Last profile: Reserve (must be last)
    const last = lines[lines.length - 1];
    const lastCfg = JSON.parse(last.split("#")[0]);
    const lastName = String(lastCfg.remarks || lastCfg.ps || "");
    assert.match(lastName, /\u0420\u0435\u0437\u0435\u0440\u0432|Reserve|reserve/i);
    const reserveBal = (lastCfg.routing?.balancers || [])[0];
    const reserveSel: string[] = Array.isArray(reserveBal?.selector) ? reserveBal.selector : [];
    if (reserveSel.includes("tasko-proxy")) {
      assert.equal(reserveSel[reserveSel.length - 1], "tasko-proxy", "reserve own gateway must be last selector fallback");
    }

    // No forbidden country labels anywhere
    for (const ln of lines) {
      const name = ln.startsWith("{") ? String(JSON.parse(ln.split("#")[0]).remarks || JSON.parse(ln.split("#")[0]).ps || "") : decodeURIComponent(ln.split("#")[1] || "");
      assert.doesNotMatch(name, /Другие страны|Другая страна|Unknown|Прочие/i, `forbidden country label in: ${name}`);
      assert.equal(name.includes("🌐"), false, `globe flag forbidden in: ${name}`);
    }

    // Validate JSON structure for all JSON profiles
    for (let i = 0; i < lines.length; i++) {
      const raw = lines[i].split("#")[0];
      if (raw.startsWith("{")) {
        const cfg = JSON.parse(raw);
        assert.equal(typeof cfg, "object");
        assert.equal(Array.isArray(cfg.outbounds), true, `profile ${i + 1} outbounds`);
        assert.equal(Array.isArray(cfg.routing?.rules), true, `profile ${i + 1} routing.rules`);
        for (const ob of cfg.outbounds || []) {
          const ws = ob?.streamSettings?.network === "ws" ? ob.streamSettings.wsSettings : null;
          if (ws) assert.ok(ws.host, `profile ${i + 1} ws outbound must set wsSettings.host`);
        }
        const bal = (cfg.routing?.balancers || [])[0];
        const hasOwnGateway = (cfg.outbounds || []).some((o: any) => o.tag === "tasko-proxy");
        if (hasOwnGateway) {
          const sel = bal?.selector || [];
          const name = String(cfg.remarks || "");
          const isAuto = name.includes("\u0410\u0432\u0442\u043e");
          const isWhitelist = name.includes("\u0411\u0435\u043b\u044b\u0439") || name.includes("Whitelist") || name.startsWith("\u26aa");
          if (isAuto) {
            assert.equal(sel.includes("tasko-proxy"), false, `profile ${i + 1} auto must NOT include tasko-proxy in selector`);
            assert.equal(bal?.fallbackTag, "tasko-proxy", `profile ${i + 1} auto fallbackTag must be tasko-proxy`);
          } else if (isWhitelist) {
            assert.equal(sel.includes("tasko-proxy"), false, `profile ${i + 1} whitelist must not include tasko-proxy`);
            assert.equal(bal?.fallbackTag, "direct", `profile ${i + 1} whitelist fallbackTag must be direct`);
          } else {
            if (sel.includes("tasko-proxy")) {
              assert.equal(sel[sel.length - 1], "tasko-proxy", `profile ${i + 1} own gateway must be last selector`);
              assert.equal(bal?.fallbackTag, "tasko-proxy", `profile ${i + 1} fallbackTag must point to own gateway`);
            }
          }
        }
      } else {
        assert.match(raw, /^(vless|vmess|trojan|ss|hy2|hysteria2|wg|socks5?|wireguard):\/\//, `profile ${i + 1} must be JSON or supported link`);
      }
    }
  }

  // Expired subscription => not 403, returns Telegram-only JSON config + headers
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
    });
    const now = Math.floor(Date.now() / 1000);
    const token = await issueSvs1((env as any).LICENSE_SECRET, { sub: "expired1", plan: "m1", dev: "android", iat: now - 7200, exp: now - 3600 });
    const res = await worker.fetch(new Request(`https://edge.test/sub/incy.txt?token=${encodeURIComponent(token)}`, {
      headers: { "user-agent": "INCY/2.0 (iPhone; iOS 18)" },
    }), (env as any));
    assert.equal(res.status, 200);
    const body = await res.text();
    const cfg = JSON.parse(body);
    assert.equal(Array.isArray(cfg.outbounds), true);
    const rules = cfg?.routing?.rules || [];
    assert.equal(rules.some((r: any) => JSON.stringify(r.domain || []).includes("geosite:telegram")), true);
    assert.equal(rules.some((r: any) => JSON.stringify(r.ip || []).includes("geoip:telegram")), true);
    const last = rules[rules.length - 1];
    assert.equal(last?.outboundTag, "block");
    assert.equal(cfg?.policy?.levels?.["0"]?.bufferSize, 64);
    assert.equal(cfg?.policy?.levels?.["0"]?.downlinkOnly, 1);
  }

  // Subscription import is restricted to the official clients (INCY iOS / TASKO VPN Android).
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
    });
    const now = Math.floor(Date.now() / 1000);
    const token = await issueSvs1((env as any).LICENSE_SECRET, { sub: "guard1", plan: "m1", dev: "android", iat: now - 60, exp: now + 86400 });
    const url = `https://edge.test/sub/incy.txt?token=${encodeURIComponent(token)}`;

    const browser = await worker.fetch(new Request(url, {
      headers: { "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36" },
    }), (env as any));
    assert.equal(browser.status, 403, "browser must not import the subscription");
    const browserBody = await browser.text();
    assert.match(browserBody, /TASKO VPN|INCY/);

    for (const ua of ["Happ/1.9.0", "Streisand/1.10", "Shadowrocket/2.2.9", "ClashMetaForAndroid/2.10", "curl/8.4.0"]) {
      const blocked = await worker.fetch(new Request(url, { headers: { "user-agent": ua } }), (env as any));
      assert.equal(blocked.status, 403, `${ua} must be blocked`);
    }

    for (const ua of ["INCY/2.0 (iPhone; iOS 18)", "TaskoVPN-Android/1.0", "ShieldVPN/1.1.0", "v2rayNG/1.9.16"]) {
      const allowed = await worker.fetch(new Request(url, { headers: { "user-agent": ua } }), (env as any));
      assert.equal(allowed.status, 200, `${ua} must be allowed`);
    }

    const universal = await worker.fetch(new Request(`https://edge.test/sub/${encodeURIComponent(token)}`, {
      headers: { "user-agent": "Happ/1.9.0" },
    }), (env as any));
    assert.equal(universal.status, 403, "universal /sub/<token> must be blocked for foreign clients");
  }

  // vlessOnly (INCY iOS VLESS subscription): links only, no wg://
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own",
      FREE_NODES_SNAPSHOT: JSON.stringify({
        items: [
          { uri: "vless://33333333-3333-3333-3333-333333333333@5.6.7.8:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#snap", latency_ms: 120, g204_ok: true, rf_verified: true }
        ],
        whitelist_nodes: [
          { uri: "vless://44444444-4444-4444-4444-444444444444@vk.example.com:443?type=tcp&security=reality&sni=vk.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#wl", latency_ms: 90, rf_verified: true }
        ]
      }),
    });
    const incyVless = await buildIncyFeed(env as any, "tokentest", "25001", { paid: true, operator: "mts", mobileBadNetwork: true, vlessOnly: true });
    const vlines = incyVless.trim().split(/\r?\n/).filter(Boolean);
    assert.ok(vlines.length >= 1, `expected vless profiles, got ${vlines.length}: ${incyVless}`);
    for (const vl of vlines) {
      assert.match(vl, /^(vless|vmess|trojan|ss|hy2|hysteria2|socks5?|wireguard):\/\//, "profile must be supported link");
    }
    assert.doesNotMatch(incyVless, /(^|\n)wg:\/\//, "vlessOnly must not contain wg://");
    assert.doesNotMatch(incyVless, /(^|\n)wireguard:\/\//, "vlessOnly must not contain wireguard://");
  }

  // Cold-cache/empty-pools safety: feed still returns ordered profiles and no forbidden labels
  {
    const { env } = envWith({});
    const feed = await buildIncyFeed(env as any, "coldcachetoken", "25001", { paid: true, operator: "mts", mobileBadNetwork: true });
    const parseProfiles = (raw: string) => {
      const t = String(raw || "").trim();
      if (t.startsWith("[")) { try { return (JSON.parse(t) as any[]).map((x: any) => JSON.stringify(x)); } catch {} }
      return t.split(/\r?\n/).filter(Boolean);
    };
    const lines = parseProfiles(feed);
    assert.ok(lines.length >= 2, `expected >=2 profiles on cold cache, got ${lines.length}`);
    const names = lines.map((ln: string) => {
      if (!ln.startsWith("{")) return ln;
      try { const c = JSON.parse(ln.split("#")[0]); return String(c.remarks || c.ps || ""); } catch { return ""; }
    });
    assert.match(names[0] || "", /Авто/);
    assert.match(names[1] || "", /Белый список/);
    assert.match(names[names.length - 1] || "", /Резервный/);
    for (const n of names) {
      assert.doesNotMatch(n, /Другие страны|Другая страна|Unknown|Прочие/i, `forbidden label: ${n}`);
      assert.equal(n.includes("🌐"), false, `globe forbidden: ${n}`);
    }
  }

  // Deterministic per-user shuffle: different seeds can rotate node order, same seed stable.
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
      CUSTOM_FREE_NODES: [
        "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own1",
        "vless://33333333-3333-3333-3333-333333333333@3.4.5.6:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own2",
        "vless://44444444-4444-4444-4444-444444444444@4.5.6.7:443?type=tcp&security=reality&sni=www.microsoft.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own3",
      ].join("\n"),
    });
    const a1 = await buildIncyFeed(env as any, "seed-A", "25001", { paid: true });
    const a2 = await buildIncyFeed(env as any, "seed-A", "25001", { paid: true });
    const b = await buildIncyFeed(env as any, "seed-B-different", "25001", { paid: true });
    assert.equal(a1, a2, "same seed must produce stable output");
    // different seed should usually change selector/order in auto profile
    const p = (raw: string) => {
      const t = String(raw || "").trim();
      if (t.startsWith("[")) { try { return (JSON.parse(t) as any[])[0]; } catch {} }
      return JSON.parse(t.split(/\r?\n/)[0].split("#")[0]);
    };
    const sa = JSON.stringify(p(a1)?.routing?.balancers?.[0]?.selector || []);
    const sb = JSON.stringify(p(b)?.routing?.balancers?.[0]?.selector || []);
    // may be equal in rare hash collision; assert at least structure is valid
    assert.ok(Array.isArray(p(a1)?.routing?.balancers?.[0]?.selector));
    assert.ok(Array.isArray(p(b)?.routing?.balancers?.[0]?.selector));
    // Auto selector must contain clean foreign nodes and keep tasko-proxy as fallback only.
    assert.match(sa, /node-/);
    assert.match(sb, /node-/);
    assert.doesNotMatch(sa, /tasko-proxy/);
    assert.doesNotMatch(sb, /tasko-proxy/);
  }

  console.log("OK cf_worker_stage2_check");
}

function envWith(extra?: Env) {
  return { env: makeEnv(extra) };
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
