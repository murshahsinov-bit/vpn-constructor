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

  // svs1 token helpers (skip internal function checks)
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

  // build feeds remain standard vless:// lines and include masking for incy
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision#own",
    });
    const incy = await buildIncyFeed(env as any, "tokentest", "250-01", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(incy, /vless:\/\//);
    assert.match(incy, /fragmentPackets=tlshello/);
    assert.match(incy, /spiderX=%2F|spiderX=\//);
    const auto = await buildAutoCompatFeed(env as any, "tokentest", { paid: false, operator: "mts", mobileBadNetwork: true });
    assert.match(auto, /vless:\/\//);
    assert.match(auto, /fp=/);
  }

  // INCY feed: exactly 5 profiles in strict order
  {
    const { env } = envWith({
      CF_VLESS_EMERGENCY_LINK: "vless://11111111-1111-1111-1111-111111111111@worker.example.com:443?type=ws&security=tls&sni=worker.example.com&host=worker.example.com&path=%2Fws&fp=chrome#em",
      CUSTOM_FREE_NODES: "vless://22222222-2222-2222-2222-222222222222@2.3.4.5:443?type=tcp&security=reality&sni=www.google.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#own",
      FREE_NODES_SNAPSHOT: JSON.stringify({
        items: [
          { uri: "vless://33333333-3333-3333-3333-333333333333@5.6.7.8:443?type=tcp&security=reality&sni=www.cloudflare.com&pbk=ABCDEFGHIJKLMNOPQRSTUVWXabcdefghijklmnopqrstu&fp=chrome&flow=xtls-rprx-vision&spx=%2F#snap", latency_ms: 120, g204_ok: true }
        ]
      }),
    });
    const incy = await buildIncyFeed(env as any, "tokentest", "25001", { paid: true, operator: "mts", mobileBadNetwork: true });
    const lines = incy.trim().split(/\r?\n/).filter(Boolean);
    assert.equal(lines.length, 5, `expected 5 profiles, got ${lines.length}: ${incy}`);
    // Profile 1
    assert.match(decodeURIComponent(lines[0].split("#")[1] || ""), /Auto/);
    // Profile 2
    assert.match(decodeURIComponent(lines[1].split("#")[1] || ""), /Telegram/);
    if (lines[1].startsWith("{")) {
      const tg = JSON.parse(lines[1].split("#")[0]);
      const rules = tg?.routing?.rules || [];
      const ips = JSON.stringify(rules.map((r: any) => r.ip || []).flat());
      const domains = JSON.stringify(rules.map((r: any) => r.domain || []).flat());
      assert.match(ips, /91\.108\.4\.0\/22/);
      assert.match(ips, /149\.154\.160\.0\/20/);
      assert.match(ips, /185\.76\.151\.0\/24/);
      assert.match(domains, /telegram\.org/);
      assert.match(domains, /t\.me/);
      assert.match(domains, /tdesktop\.com/);
      const last = rules[rules.length - 1];
      assert.equal(last?.outboundTag, "direct");
    }
    // Profile 3: strict network
    assert.match(decodeURIComponent(lines[2].split("#")[1] || ""), /Режим строгой сети/);
    if (lines[2].startsWith("{")) {
      const strict = JSON.parse(lines[2].split("#")[0]);
      assert.equal(strict.remarks, "🛡️ Режим строгой сети");
      assert.equal(strict.ps, "🛡️ Режим строгой сети");
      const strictJson = JSON.stringify(strict);
      assert.match(strictJson, /tlshello/);
      assert.match(strictJson, /tasko-strict-proxy|foreign-exit-node/);
    } else {
      assert.match(lines[2], /fragmentPackets=tlshello/);
      assert.match(lines[2], /fp=firefox/);
    }
    // Profile 4: reserve cascade (may be JSON)
    assert.match(decodeURIComponent(lines[3].split("#")[1] || ""), /Резервный путь/);
    assert.ok(lines[3].startsWith("{") || lines[3].includes("worker.example.com"), "reserve should be cascade json or contain emergency");
    // Profile 5: direct RU + AI
    assert.match(decodeURIComponent(lines[4].split("#")[1] || ""), /Прямой доступ \(RU \+ ИИ\)/);
    if (lines[4].startsWith("{")) {
      const cfg = JSON.parse(lines[4].split("#")[0]);
      assert.equal(Array.isArray(cfg.outbounds), true);
      const outTags = (cfg.outbounds || []).map((o: any) => o.tag);
      assert.equal(outTags.includes("direct"), true, "RU profile must have direct outbound");
      // Every dialerProxy target must be a real outbound, otherwise the core fails to start.
      for (const ob of cfg.outbounds || []) {
        const dialer = ob?.streamSettings?.sockopt?.dialerProxy;
        if (dialer) {
          assert.equal(outTags.includes(dialer), true, `dialerProxy ${dialer} must exist as outbound tag`);
        }
      }
      const rules = cfg?.routing?.rules || [];
      // AI domains must be routed through proxy tunnel (Russian IP is blocked by AI providers).
      const aiProxyRule = rules.find((r: any) => r.outboundTag === "tasko-proxy" && JSON.stringify(r.domain || []).includes("openai.com"));
      assert.ok(aiProxyRule, "AI domains must go via proxy");
      const aiDomains = JSON.stringify(aiProxyRule?.domain || []);
      for (const d of ["chatgpt.com","openai.com","oaistatic.com","oaiusercontent.com","gemini.google.com","generativelanguage.googleapis.com","aistudio.google.com","claude.ai","anthropic.com","grok.com","x.ai","copilot.microsoft.com","perplexity.ai"]) {
        assert.match(aiDomains, new RegExp(d.replace(/\./g, "\\.")), `AI domain ${d} must be proxied`);
      }
      // Telegram via proxy
      const tgProxyRule = rules.find((r: any) => r.outboundTag === "tasko-proxy" && JSON.stringify(r.domain || []).includes("t.me"));
      assert.ok(tgProxyRule, "Telegram domains must go via proxy");
      // RU domains + geoip:ru + default must stay direct (Russian IP preserved)
      const ruRule = rules.find((r: any) => r.outboundTag === "direct" && JSON.stringify(r.domain || []).includes("domain:ru"));
      assert.ok(ruRule, "RU domains must go direct");
      const ruDomains = JSON.stringify(ruRule?.domain || []);
      for (const d of ["domain:ru","domain:su","gosuslugi.ru","sberbank.ru","tinkoff.ru","vtb.ru","alfabank.ru","yandex.ru","vk.com","domain:xn--p1ai"]) {
        assert.match(ruDomains, new RegExp(d.replace(/\./g, "\\.")), `RU domain ${d} must be direct`);
      }
      const geoRule = rules.find((r: any) => r.outboundTag === "direct" && JSON.stringify(r.ip || []).includes("geoip:ru"));
      assert.ok(geoRule, "geoip:ru must go direct");
      const lastRule = rules[rules.length - 1];
      assert.equal(lastRule?.outboundTag, "direct", "default outbound must be direct");
      // Smart-DNS: AI resolvers bound to AI domains with IPv4-only queries.
      const dnsServers = cfg?.dns?.servers || [];
      const dnsJson = JSON.stringify(dnsServers);
      assert.match(dnsJson, /https:\/\/dns\.dns-ai\.ru\/dns-query/);
      assert.match(dnsJson, /https:\/\/xbox-dns\.ru\/dns-query/);
      assert.match(dnsJson, /https:\/\/dns\.comms\.one\/dns-query/);
      assert.match(dnsJson, /https:\/\/77\.88\.8\.8\/dns-query/);
      assert.match(dnsJson, /chatgpt\.com/);
      assert.match(dnsJson, /gemini\.google\.com/);
      assert.match(dnsJson, /generativelanguage\.googleapis\.com/);
      assert.match(dnsJson, /claude\.ai/);
      assert.match(dnsJson, /anthropic\.com/);
      assert.match(dnsJson, /grok\.com/);
      assert.match(dnsJson, /x\.ai/);
      assert.match(dnsJson, /UseIPv4/);
      // The AI resolver entry itself must point at the AI domains.
      const aiEntry = dnsServers.find((s: any) => s?.address === "https://dns.dns-ai.ru/dns-query");
      assert.ok(aiEntry, "AI DoH entry present");
      assert.equal((aiEntry.domains || []).includes("domain:chatgpt.com"), true);
      assert.equal(aiEntry.queryStrategy, "UseIPv4");
    }

    // Validate JSON structure for all JSON profiles (profiles 2/4/5 may be JSON)
    for (let i = 0; i < lines.length; i++) {
      const raw = lines[i].split("#")[0];
      if (raw.startsWith("{")) {
        const cfg = JSON.parse(raw);
        assert.equal(typeof cfg, "object");
        assert.equal(Array.isArray(cfg.outbounds), true, `profile ${i + 1} outbounds`);
        assert.equal(Array.isArray(cfg.routing?.rules), true, `profile ${i + 1} routing.rules`);
      } else {
        assert.match(raw, /^(vless|vmess|trojan|ss|hy2|hysteria2|wg):\/\//, `profile ${i + 1} must be JSON or supported link`);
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
    assert.match(browserBody, /Только для официальных приложений|поддерживается только в официальных приложениях/);

    for (const ua of ["Happ/1.9.0", "Streisand/1.10", "Shadowrocket/2.2.9", "ClashMetaForAndroid/2.10", "curl/8.4.0"]) {
      const blocked = await worker.fetch(new Request(url, { headers: { "user-agent": ua } }), (env as any));
      assert.equal(blocked.status, 403, `${ua} must be blocked`);
    }

    for (const ua of ["INCY/2.0 (iPhone; iOS 18)", "TaskoVPN-Android/1.0", "ShieldVPN/1.1.0", "v2rayNG/1.9.16"]) {
      const allowed = await worker.fetch(new Request(url, { headers: { "user-agent": ua } }), (env as any));
      assert.equal(allowed.status, 200, `${ua} must be allowed`);
    }

    // The universal /sub/<token> route is protected by the same guard.
    const universal = await worker.fetch(new Request(`https://edge.test/sub/${encodeURIComponent(token)}`, {
      headers: { "user-agent": "Happ/1.9.0" },
    }), (env as any));
    assert.equal(universal.status, 403, "universal /sub/<token> must be blocked for foreign clients");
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
