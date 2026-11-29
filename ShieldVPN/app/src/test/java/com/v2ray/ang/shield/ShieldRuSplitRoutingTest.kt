package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldRuSplitRoutingTest {

    @Test
    fun `adds ru direct rules and final proxy catch all`() {
        val config = baseConfig()

        val changed = ShieldRuSplitRouting.apply(config)

        assertTrue(changed)
        val rules = config.routing.rules
        assertTrue(rules.any { it.outboundTag == AppConfig.TAG_DIRECT && it.domain?.contains("domain:ru") == true })
        assertTrue(rules.any { it.outboundTag == AppConfig.TAG_DIRECT && it.domain?.contains("domain:xn--p1ai") == true })
        assertTrue(rules.any { it.outboundTag == AppConfig.TAG_DIRECT && it.domain?.contains("geosite:category-ru") == true })
        assertTrue(rules.any { it.outboundTag == AppConfig.TAG_DIRECT && it.ip?.contains("geoip:ru") == true })
        assertTrue(rules.any { it.outboundTag == AppConfig.TAG_DIRECT && it.ip?.contains("geoip:private") == true })

        val last = rules.last()
        assertEquals(AppConfig.TAG_PROXY, last.outboundTag)
        assertEquals("0-65535", last.port)
    }

    @Test
    fun `does not duplicate required ru rules`() {
        val config = baseConfig()

        assertTrue(ShieldRuSplitRouting.apply(config))
        val sizeAfterFirst = config.routing.rules.size
        assertEquals(false, ShieldRuSplitRouting.apply(config))
        assertEquals(sizeAfterFirst, config.routing.rules.size)
    }

    @Test
    fun `moves existing proxy catch all to the end`() {
        val config = baseConfig()
        config.routing.rules.add(
            V2rayConfig.RoutingBean.RulesBean(
                port = "0-65535",
                outboundTag = AppConfig.TAG_PROXY,
                network = "tcp,udp",
            ),
        )
        config.routing.rules.add(
            V2rayConfig.RoutingBean.RulesBean(
                domain = arrayListOf("domain:example.com"),
                outboundTag = AppConfig.TAG_DIRECT,
            ),
        )

        ShieldRuSplitRouting.apply(config)

        val last = config.routing.rules.last()
        assertEquals(AppConfig.TAG_PROXY, last.outboundTag)
        assertEquals("0-65535", last.port)
        assertTrue(config.routing.rules.indexOfFirst { it.domain?.contains("domain:example.com") == true } < config.routing.rules.lastIndex)
    }

    @Test
    fun `keeps balancer catch all as final rule`() {
        val config = baseConfig(outboundTags = listOf(AppConfig.TAG_DIRECT))
        config.routing.rules.add(
            V2rayConfig.RoutingBean.RulesBean(
                network = "tcp,udp",
                balancerTag = AppConfig.TAG_BALANCER,
            ),
        )

        ShieldRuSplitRouting.apply(config)

        val last = config.routing.rules.last()
        assertEquals(AppConfig.TAG_BALANCER, last.balancerTag)
        assertTrue(last.outboundTag.isNullOrBlank())
    }

    private fun baseConfig(outboundTags: List<String> = listOf(AppConfig.TAG_PROXY, AppConfig.TAG_DIRECT)): V2rayConfig {
        return V2rayConfig(
            log = V2rayConfig.LogBean(),
            inbounds = arrayListOf(),
            outbounds = outboundTags.mapTo(arrayListOf()) { tag ->
                V2rayConfig.OutboundBean(tag = tag, protocol = "freedom")
            },
            routing = V2rayConfig.RoutingBean(domainStrategy = "AsIs", rules = arrayListOf()),
        )
    }
}
