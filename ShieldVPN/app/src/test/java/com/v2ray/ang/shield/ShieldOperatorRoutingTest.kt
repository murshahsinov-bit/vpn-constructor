package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldOperatorRoutingTest {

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
    fun routesOperatorDomainsThroughProxy() {
        val config = config(AppConfig.TAG_PROXY, AppConfig.TAG_DIRECT)

        assertTrue(ShieldOperatorRouting.apply(config, "250-01"))

        val rule = config.routing.rules[0]
        assertEquals(AppConfig.TAG_PROXY, rule.outboundTag)
        assertEquals("tcp,udp", rule.network)
        assertTrue(rule.domain?.contains("domain:yandex.ru") == true)
        assertTrue(rule.domain?.contains("domain:gosuslugi.ru") == true)
    }

    @Test
    fun skipsConfigsWithoutProxyOutbound() {
        val config = config(AppConfig.TAG_DIRECT)

        assertFalse(ShieldOperatorRouting.apply(config, "250-01"))
        assertTrue(config.routing.rules.isEmpty())
    }

    @Test
    fun doesNotDuplicateExistingRule() {
        val config = config(AppConfig.TAG_PROXY)
        assertTrue(ShieldOperatorRouting.apply(config, "250-01"))

        assertFalse(ShieldOperatorRouting.apply(config, "250-01"))
        assertEquals(1, config.routing.rules.size)
    }
}
