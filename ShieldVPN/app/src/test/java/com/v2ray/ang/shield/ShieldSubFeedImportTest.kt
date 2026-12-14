package com.v2ray.ang.shield

import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.handler.AngConfigManager
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/**
 * The panel feed is five lines: one vless link and four JSON Xray configs.
 * Android used to silently drop every JSON line, so the user saw a single server.
 * These tests pin the line parser that fixed it.
 */
class ShieldSubFeedImportTest {

    private val directRuJson = """
        {"log":{"loglevel":"warning"},"inbounds":[],"dns":{"servers":[{"address":"https://dns.dns-ai.ru/dns-query"}]},
        "outbounds":[{"tag":"direct-clean","protocol":"freedom","settings":{}}],
        "observatory":{"subjectSelector":["direct-clean"],"probeURL":"https://cp.cloudflare.com/generate_204"},
        "routing":{"rules":[{"type":"field","network":"tcp,udp","outboundTag":"direct-clean"}]}}
    """.trimIndent().replace("\n", "")

    @Test
    fun `json profile line keeps its decoded remark and raw config`() {
        val parsed = AngConfigManager.parseJsonLineProfile(
            directRuJson + "#%F0%9F%9A%80%20%D0%9F%D1%80%D1%8F%D0%BC%D0%BE%D0%B9%20%D0%B4%D0%BE%D1%81%D1%82%D1%83%D0%BF",
            "shield_default_subscription",
            null,
        )

        assertNotNull(parsed)
        assertEquals("🚀 Прямой доступ", parsed!!.profile.remarks)
        assertEquals(EConfigType.CUSTOM, parsed.profile.configType)
        assertEquals("shield_default_subscription", parsed.profile.subscriptionId)
        assertNotNull(parsed.rawConfig)
        assertTrue(parsed.rawConfig!!.contains("\"dns\""))
        assertEquals(directRuJson, parsed.rawConfig)
    }

    @Test
    fun `json profile without remark falls back to the subscription title`() {
        val subItem = com.v2ray.ang.dto.entities.SubscriptionItem().apply { remarks = "TASKO VPN" }

        val parsed = AngConfigManager.parseJsonLineProfile(directRuJson, "sub", subItem)

        assertNotNull(parsed)
        assertEquals("TASKO VPN", parsed!!.profile.remarks)
    }

    @Test
    fun `vless link is not treated as a json profile`() {
        val link = "vless://00000000-0000-4000-8000-000000000001@1.2.3.4:443?type=tcp&security=reality#Auto"
        assertNull(AngConfigManager.parseJsonLineProfile(link, "sub", null))
    }
}
