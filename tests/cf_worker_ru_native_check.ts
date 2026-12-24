import assert from "node:assert/strict";

async function main() {
  const worker: any = await import("../cloudflare/worker.ts");
  const pools: any = await import("../cloudflare/src/dynamic_pools.ts");
  const { hardenVless, isNativeRuNodeLink } = worker;
  const { isRuNativeRepo } = pools;

  // RF repo classification is source-based, not SNI-based.
  assert.equal(isRuNativeRepo("igareck/vpn-configs-for-russia"), true);
  assert.equal(isRuNativeRepo("zieng2/wl"), true);
  assert.equal(isRuNativeRepo("NullCoreDeveloper/cyberportal-mirror"), true);
  assert.equal(isRuNativeRepo("kort0881/vpn-vless-configs-russia"), true);
  assert.equal(isRuNativeRepo("aviamastersgh/vpn-free-russia"), true);
  assert.equal(isRuNativeRepo("Epodonios/v2ray-configs"), false);
  assert.equal(isRuNativeRepo("barry-far/V2ray-Configs"), false);

  // RU repo link with FOREIGN SNI must stay byte-identical when source-marked native.
  const ruRepoForeignSni = "vless://11111111-2222-3333-4444-555555555555@203.0.113.10:443?type=tcp&security=reality&sni=cdn.example.com&pbk=pub&fp=chrome&sid=abcd&spx=%2F#RU%20Node";
  const nativeKeys = new Set([ruRepoForeignSni.split("#")[0]]);
  assert.equal(isNativeRuNodeLink(ruRepoForeignSni, nativeKeys), true);
  assert.equal(hardenVless(ruRepoForeignSni, 0, true, true, nativeKeys), ruRepoForeignSni);
  assert.equal(hardenVless(ruRepoForeignSni, 3, true, true, Array.from(nativeKeys)), ruRepoForeignSni);

  // Same foreign-SNI link WITHOUT source marker is foreign: rescue params are added.
  const rescued = hardenVless(ruRepoForeignSni, 0, true, true);
  assert.notEqual(rescued, ruRepoForeignSni);
  const q = new URL(rescued).searchParams;
  assert.equal(q.get("fragmentPackets"), "tlshello");
  assert.ok(q.get("fragment"));
  assert.ok(q.get("fragmentLength"));
  assert.ok(q.get("fragmentInterval"));
  assert.ok(q.get("noisesPacket"));

  // RU-SNI link is preserved even without source marker (existing heuristic fallback).
  const ruSni = "vless://11111111-2222-3333-4444-555555555555@203.0.113.11:443?type=tcp&security=reality&sni=www.yandex.ru&pbk=pub#RU%20Sni";
  assert.equal(hardenVless(ruSni, 0, false, false), ruSni);
  assert.equal(hardenVless(ruSni, 0, true, true, nativeKeys), ruSni);

  // Seeded pools expose nativeRuKeys for bundled RF whitelist sources.
  const seeded = await pools.fetchDynamicCountryPools(undefined, { fast: true });
  assert.ok(Array.isArray(seeded.nativeRuKeys));
  for (const l of seeded.whitelist.slice(0, 5)) {
    assert.ok(seeded.nativeRuKeys.includes(String(l).split("#")[0]), "seed whitelist link must be marked native");
  }

  console.log("cf_worker_ru_native_check OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
