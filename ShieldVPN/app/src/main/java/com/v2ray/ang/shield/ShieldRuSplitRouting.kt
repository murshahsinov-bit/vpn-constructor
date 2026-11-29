package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig

/**
 * Enforces the WHITE_RUSSIA split for every built ShieldVPN config.
 *
 * Requirements:
 * - RU domains/IPs and local networks/domains must go direct.
 * - .ru and .рф must go direct even when geo assets are incomplete.
 * - A final proxy catch-all must remain, so foreign traffic never leaks direct.
 *
 * This is applied at config-build time so a subscription refresh or operator feed
 * cannot silently overwrite the split. Existing panel/media/operator prepends stay
 * ahead of user rules; we only add missing required rules and ensure the catch-all
 * is last.
 */
object ShieldRuSplitRouting {

    private val RU_DOMAIN_RULE = arrayListOf(
        "domain:ru",
        "domain:xn--p1ai",
        "geosite:category-ru",
    )

    private val RU_IP_RULE = arrayListOf("geoip:ru")

    private val PRIVATE_IP_RULE = arrayListOf("geoip:private")
    private val PRIVATE_DOMAIN_RULE = arrayListOf("geosite:private")

    fun apply(config: V2rayConfig): Boolean {
        ensureDirectOutbound(config)
        ensureProxyOutbound(config)

        var changed = false
        val rules = config.routing.rules

        changed = ensureDirectRule(
            rules,
            domain = RU_DOMAIN_RULE,
            ip = null,
            outboundTag = AppConfig.TAG_DIRECT,
        ) || changed
        changed = ensureDirectRule(
            rules,
            domain = null,
            ip = RU_IP_RULE,
            outboundTag = AppConfig.TAG_DIRECT,
        ) || changed
        changed = ensureDirectRule(
            rules,
            domain = PRIVATE_DOMAIN_RULE,
            ip = null,
            outboundTag = AppConfig.TAG_DIRECT,
        ) || changed
        changed = ensureDirectRule(
            rules,
            domain = null,
            ip = PRIVATE_IP_RULE,
            outboundTag = AppConfig.TAG_DIRECT,
        ) || changed

        changed = ensureFinalCatchAll(rules) || changed
        return changed
    }

    private fun ensureDirectOutbound(config: V2rayConfig) {
        if (config.outbounds.any { it.tag == AppConfig.TAG_DIRECT }) return
        config.outbounds.add(
            V2rayConfig.OutboundBean(
                tag = AppConfig.TAG_DIRECT,
                protocol = "freedom",
                settings = V2rayConfig.OutboundBean.OutSettingsBean(),
                streamSettings = null,
                mux = null,
            ),
        )
    }

    private fun ensureProxyOutbound(config: V2rayConfig) {
        if (config.outbounds.any { it.tag == AppConfig.TAG_PROXY }) return
        // If no proxy outbound exists, do not create a fake one; catch-all will be skipped.
    }

    private fun ensureDirectRule(
        rules: ArrayList<V2rayConfig.RoutingBean.RulesBean>,
        domain: ArrayList<String>?,
        ip: ArrayList<String>?,
        outboundTag: String,
    ): Boolean {
        val exists = rules.any { rule ->
            rule.outboundTag == outboundTag &&
                (domain == null || rule.domain?.containsAll(domain) == true) &&
                (ip == null || rule.ip?.containsAll(ip) == true)
        }
        if (exists) return false

        // Insert before final catch-all if present, otherwise append.
        val catchAllIndex = rules.indexOfFirst { isCatchAllProxy(it) }
        val rule = V2rayConfig.RoutingBean.RulesBean(
            domain = domain?.let { ArrayList(it) },
            ip = ip?.let { ArrayList(it) },
            outboundTag = outboundTag,
            network = "tcp,udp",
        )
        if (catchAllIndex >= 0) {
            rules.add(catchAllIndex, rule)
        } else {
            rules.add(rule)
        }
        return true
    }

    private fun ensureFinalCatchAll(rules: ArrayList<V2rayConfig.RoutingBean.RulesBean>): Boolean {
        // If a balancer catch-all exists (policy group), keep it as final.
        val balancerCatchAllIndex = rules.indexOfLast { isBalancerCatchAll(it) }
        if (balancerCatchAllIndex >= 0) {
            if (balancerCatchAllIndex == rules.lastIndex) return false
            val rule = rules.removeAt(balancerCatchAllIndex)
            rules.add(rule)
            return true
        }

        val existingIndex = rules.indexOfLast { isCatchAllProxy(it) }
        if (existingIndex >= 0) {
            if (existingIndex == rules.lastIndex) return false
            val rule = rules.removeAt(existingIndex)
            rules.add(rule)
            return true
        }

        val rule = V2rayConfig.RoutingBean.RulesBean(
            port = "0-65535",
            outboundTag = AppConfig.TAG_PROXY,
            network = "tcp,udp",
        )
        rules.add(rule)
        return true
    }

    private fun isBalancerCatchAll(rule: V2rayConfig.RoutingBean.RulesBean): Boolean {
        if (rule.balancerTag.isNullOrBlank()) return false
        if (!rule.domain.isNullOrEmpty()) return false
        if (!rule.ip.isNullOrEmpty()) return false
        if (!rule.protocol.isNullOrEmpty()) return false
        if (!rule.inboundTag.isNullOrEmpty()) return false
        if (!rule.process.isNullOrEmpty()) return false
        if (!rule.source.isNullOrEmpty()) return false
        if (!rule.sourcePort.isNullOrEmpty()) return false
        if (!rule.attrs.isNullOrEmpty()) return false
        val port = rule.port?.trim()
        val network = rule.network?.trim()?.lowercase()
        val portIsCatchAll = port.isNullOrEmpty() || port == "0-65535" || port == "1-65535"
        val networkIsCatchAll = network.isNullOrEmpty() || network == "tcp,udp" || network == "udp,tcp"
        val ipIsCatchAll = rule.ip?.any { it == "0.0.0.0/0" || it == "::/0" } == true
        return ipIsCatchAll || (portIsCatchAll && networkIsCatchAll)
    }

    internal fun isCatchAllProxy(rule: V2rayConfig.RoutingBean.RulesBean): Boolean {
        if (rule.outboundTag != AppConfig.TAG_PROXY) return false
        if (rule.balancerTag != null) return false
        if (!rule.domain.isNullOrEmpty()) return false
        if (!rule.ip.isNullOrEmpty()) return false
        if (!rule.protocol.isNullOrEmpty()) return false
        if (!rule.inboundTag.isNullOrEmpty()) return false
        if (!rule.process.isNullOrEmpty()) return false
        if (!rule.source.isNullOrEmpty()) return false
        if (!rule.sourcePort.isNullOrEmpty()) return false
        if (!rule.attrs.isNullOrEmpty()) return false
        val port = rule.port?.trim()
        val network = rule.network?.trim()?.lowercase()
        val portIsCatchAll = port.isNullOrEmpty() || port == "0-65535" || port == "1-65535"
        val networkIsCatchAll = network.isNullOrEmpty() || network == "tcp,udp" || network == "udp,tcp"
        return portIsCatchAll && networkIsCatchAll
    }
}
