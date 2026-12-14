package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/**
 * Locks the Smart-DNS contract that lets ChatGPT / Gemini / Claude open from a RU exit IP.
 */
class ShieldSmartDnsTest {

    @Test
    fun aiResolversMatchObjectiveOrder() {
        assertEquals(
            listOf(
                "https://dns.dns-ai.ru/dns-query",
                "https://xbox-dns.ru/dns-query",
                "https://dns.comms.one/dns-query",
            ),
            AppConfig.SMART_DNS_AI_SERVERS,
        )
        assertEquals("https://77.88.8.8/dns-query", AppConfig.SMART_DNS_RU)
    }

    @Test
    fun aiDomainsCoverEveryRequestedService() {
        val required = listOf(
            "chatgpt.com",
            "openai.com",
            "oaistatic.com",
            "gemini.google.com",
            "generativelanguage.googleapis.com",
            "claude.ai",
            "anthropic.com",
            "copilot.microsoft.com",
            "grok.com",
            "x.ai",
        )
        required.forEach { domain ->
            assertTrue(
                AppConfig.SMART_DNS_AI_DOMAINS.contains("domain:$domain"),
                "missing AI domain rule: $domain",
            )
        }
    }

    @Test
    fun russianDomainsStayOnRussianResolver() {
        listOf("ru", "xn--p1ai", "su").forEach { zone ->
            assertTrue(AppConfig.SMART_DNS_RU_DOMAINS.contains("domain:$zone"), "missing zone: $zone")
        }
        listOf("gosuslugi.ru", "sberbank.ru", "tinkoff.ru", "vtb.ru", "alfabank.ru")
            .forEach { host ->
                assertTrue(AppConfig.SMART_DNS_RU_DOMAINS.contains("domain:$host"), "missing bank: $host")
            }
    }

    @Test
    fun subscriptionUserAgentIdentifiesOurClient() {
        assertEquals("TaskoVPN-Android/1.0", AppConfig.SUBSCRIPTION_USER_AGENT)
    }

    @Test
    fun delayProbesUseNeutral204Endpoints() {
        assertTrue(AppConfig.DELAY_TEST_URL.endsWith("/generate_204"))
        assertTrue(AppConfig.DELAY_TEST_URL3.startsWith("http://"))
        assertTrue(AppConfig.DELAY_TEST_URL3.endsWith("/generate_204"))
    }
}
