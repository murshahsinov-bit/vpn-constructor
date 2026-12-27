/**
 * Smart DNS / routing helpers for subscription JSON configs.
 * Xray-core 26+ tuning: skipFallback/disableFallbackIfMatch + explicit DoH hosts.
 */

export const SMART_DNS_AI_DOMAINS = [
  "domain:chatgpt.com",
  "domain:openai.com",
  "domain:oaistatic.com",
  "domain:oaiusercontent.com",
  "domain:gemini.google.com",
  "domain:generativelanguage.googleapis.com",
  "domain:aistudio.google.com",
  "domain:claude.ai",
  "domain:anthropic.com",
  "domain:grok.com",
  "domain:x.ai",
  "domain:copilot.microsoft.com",
  "domain:perplexity.ai",
];

export const SMART_DNS_RU_DOMAINS = [
  "geosite:category-ru",
  "domain:ru",
  "domain:xn--p1ai",
  "domain:su",
  "domain:gosuslugi.ru",
  "domain:esia.gosuslugi.ru",
  "domain:nalog.ru",
  "domain:sberbank.ru",
  "domain:tbank.ru",
  "domain:tinkoff.ru",
  "domain:vtb.ru",
  "domain:alfabank.ru",
  "domain:ozon.ru",
  "domain:wb.ru",
  "domain:wildberries.ru",
  "domain:yandex.ru",
  "domain:ya.ru",
  "domain:mail.ru",
  "domain:vk.com",
  "domain:vk.ru",
  "domain:ok.ru",
  "domain:okko.tv",
  "domain:rutube.ru",
  "domain:kinopoisk.ru",
  "domain:avito.ru",
  "domain:2gis.ru",
  "domain:pochta.ru",
  "domain:rzd.ru",
  "domain:max.ru",
  "domain:government.ru",
];

export const SMART_DNS_AI_SERVERS = [
  "https://1.1.1.1/dns-query",
  "https://8.8.8.8/dns-query",
];

export const SMART_DNS_RU_SERVER = "https://77.88.8.8/dns-query";

export const SMART_DNS_HOSTS: Record<string, any> = {
  "one.one.one.one": ["1.1.1.1", "1.0.0.1"],
  "dns.google": ["8.8.8.8", "8.8.4.4"],
  "common.dot.dns.yandex.net": ["77.88.8.8", "77.88.8.1"],
};

export function buildSmartDnsConfig(opts?: { preferRuDns?: boolean }): { hosts: Record<string, any>; servers: any[]; queryStrategy: string; disableFallbackIfMatch: boolean } {
  // preferRuDns=true: for "white lists"/mobile restricted mode where only RU/whitelisted infra may work.
  if (opts?.preferRuDns) {
    return {
      hosts: SMART_DNS_HOSTS,
      servers: [
        { address: "77.88.8.8", domains: SMART_DNS_RU_DOMAINS, skipFallback: true },
        { address: "77.88.8.1" },
        "localhost",
      ],
      queryStrategy: "UseIP",
      disableFallbackIfMatch: true,
    };
  }
  return {
    hosts: SMART_DNS_HOSTS,
    servers: [
      { address: SMART_DNS_RU_SERVER, domains: SMART_DNS_RU_DOMAINS, skipFallback: true },
      { address: "https://1.1.1.1/dns-query", skipFallback: true },
      { address: "https://8.8.8.8/dns-query", skipFallback: true },
      "localhost",
    ],
    queryStrategy: "UseIP",
    disableFallbackIfMatch: true,
  };
}
