package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldMediaRoutingTest {

    private fun config(vararg tags: String) = V2rayConfig(
        log = V2rayConfig.LogBean(),
        inbounds = ArrayList(),
        outbounds = ArrayList(tags.map { V2rayConfig.OutboundBean(tag = it, protocol = "freedom") }),
        routing = V2rayConfig.RoutingBean(
            domainStrategy = "AsIs",
            rules = ArrayList(),
        ),
    )

    @Test
    fun pinsYouTubeToProxyAndDropsItsQuic() {
        val config = config(AppConfig.TAG_PROXY, AppConfig.TAG_DIRECT, AppConfig.TAG_BLOCKED)

        assertTrue(ShieldMediaRouting.apply(config))

        assertEquals(2, config.routing.rules.size)
        val quic = config.routing.rules[0]
        assertEquals(AppConfig.TAG_BLOCKED, quic.outboundTag)
        assertEquals("udp", quic.network)
        assertEquals("443", quic.port)
        assertTrue(quic.domain?.contains("domain:youtube.com") == true)

        val tunnel = config.routing.rules[1]
        assertEquals(AppConfig.TAG_PROXY, tunnel.outboundTag)
        assertEquals("tcp,udp", tunnel.network)
        assertTrue(tunnel.domain?.contains("domain:googlevideo.com") == true)
    }

    @Test
    fun skipsConfigsWithoutPlainProxyOutbound() {
        val config = config("policy-group", AppConfig.TAG_DIRECT, AppConfig.TAG_BLOCKED)

        assertFalse(ShieldMediaRouting.apply(config))
        assertTrue(config.routing.rules.isEmpty())
    }

    @Test
    fun isIdempotent() {
        val config = config(AppConfig.TAG_PROXY, AppConfig.TAG_BLOCKED)

        assertTrue(ShieldMediaRouting.apply(config))
        assertFalse(ShieldMediaRouting.apply(config))
        assertEquals(2, config.routing.rules.size)
    }

    @Test
    fun keepsUserRulesBehindMediaRules() {
        val config = config(AppConfig.TAG_PROXY, AppConfig.TAG_BLOCKED)
        config.routing.rules.add(
            V2rayConfig.RoutingBean.RulesBean(
                domain = listOf("domain:example.com"),
                outboundTag = AppConfig.TAG_DIRECT,
            ),
        )

        ShieldMediaRouting.apply(config)

        assertEquals("domain:youtube.com", config.routing.rules[1].domain?.first())
        assertEquals("domain:example.com", config.routing.rules.last().domain?.single())
    }
}
