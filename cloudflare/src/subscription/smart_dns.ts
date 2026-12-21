/**
 * Smart DNS / routing helpers for subscription JSON configs.
 * Extracted from worker.ts (problem 5 modularization).
 * Keep behavior identical to the original inline definitions.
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
  "domain:ru",
  "domain:xn--p1ai",
  "domain:su",
  "domain:gosuslugi.ru",
  "domain:sberbank.ru",
  "domain:tinkoff.ru",
  "domain:tbank.ru",
  "domain:vtb.ru",
  "domain:alfabank.ru",
  "domain:yandex.ru",
  "domain:vk.com",
];

export const SMART_DNS_AI_SERVERS = [
  "https://dns.dns-ai.ru/dns-query",
  "https://xbox-dns.ru/dns-query",
  "https://dns.comms.one/dns-query",
];

export const SMART_DNS_RU_SERVER = "https://77.88.8.8/dns-query";

export function buildSmartDnsConfig(opts?: { preferRuDns?: boolean }): { servers: any[] } {
  // preferRuDns=true: for "white lists"/mobile anti-glushilka mode where only RU/whitelisted infra may work.
  if (opts?.preferRuDns) {
    return {
      servers: [
        { address: "77.88.8.8", domains: SMART_DNS_RU_DOMAINS, skipFallback: false, queryStrategy: "UseIPv4" },
        { address: SMART_DNS_RU_SERVER, domains: SMART_DNS_RU_DOMAINS, skipFallback: true, queryStrategy: "UseIPv4" },
        { address: "77.88.8.8", queryStrategy: "UseIPv4" },
        { address: "77.88.8.1", queryStrategy: "UseIPv4" },
        { address: "localhost" },
      ],
    };
  }
  return {
    servers: [
      { address: SMART_DNS_RU_SERVER, domains: SMART_DNS_RU_DOMAINS, skipFallback: true, queryStrategy: "UseIPv4" },
      ...SMART_DNS_AI_SERVERS.map((address) => ({ address, domains: SMART_DNS_AI_DOMAINS, skipFallback: true, queryStrategy: "UseIPv4" })),
      { address: "https://1.1.1.1/dns-query", queryStrategy: "UseIPv4" },
      { address: "localhost" },
    ],
  };
}
