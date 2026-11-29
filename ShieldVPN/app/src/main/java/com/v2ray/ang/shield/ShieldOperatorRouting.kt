package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig

/**
 * Operator-aware zero-rating hint.
 *
 * Запросы к доменам из белого списка оператора идут через выбранный узел
 * (Auto под оператора подбирает сервер с подходящим SNI/транспортом). Если
 * оператор режет по IP/ASN, один SNI не помогает — это честно описано в
 * operator_data.json на бэкенде.
 */
object ShieldOperatorRouting {

    fun apply(config: V2rayConfig, plmn: String?): Boolean {
        val domains = ShieldOperatorDetector.operatorDomains(plmn)
            .distinct()
            .map { "domain:$it" }
        if (domains.isEmpty()) return false
        if (config.outbounds.none { it.tag == AppConfig.TAG_PROXY }) return false

        val alreadyRouted = config.routing.rules.any { rule ->
            rule.outboundTag == AppConfig.TAG_PROXY &&
                domains.any { domain -> rule.domain?.contains(domain) == true }
        }
        if (alreadyRouted) return false

        config.routing.rules.add(
            0,
            V2rayConfig.RoutingBean.RulesBean(
                domain = ArrayList(domains),
                outboundTag = AppConfig.TAG_PROXY,
                network = "tcp,udp",
            ),
        )
        return true
    }
}
