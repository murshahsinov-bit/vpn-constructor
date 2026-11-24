package com.v2ray.ang.shield

import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig

/**
 * Pins the YouTube hosts to the VLESS tunnel and keeps them off QUIC.
 *
 * A routing preset such as "bypass Russia" would otherwise send YouTube direct,
 * where the Russian DPI throttles every video stream. The rule is prepended so
 * neither a user rule nor the catch-all can shadow it, and it is skipped when
 * the config has no plain `proxy` outbound (a policy-group setup still sends
 * everything through the group).
 *
 * QUIC (UDP/443) is blocked for the same hosts only: XHTTP does not carry UDP
 * reliably, and a stalled QUIC handshake makes the YouTube app show an endless
 * spinner instead of falling back to TCP. Blocking just the media hosts makes
 * the player retry over the tunnel immediately, while other apps keep QUIC.
 */
object ShieldMediaRouting {

    fun apply(config: V2rayConfig): Boolean {
        val proxyTag = AppConfig.TAG_PROXY
        if (config.outbounds.none { it.tag == proxyTag }) return false
        if (config.routing.rules.any {
                it.outboundTag == proxyTag && it.domain?.contains(ShieldConfig.MEDIA_PROXY_DOMAINS.first()) == true
            }
        ) {
            return false
        }

        val hasBlock = config.outbounds.any { it.tag == AppConfig.TAG_BLOCKED }
        if (hasBlock) {
            config.routing.rules.add(
                0,
                V2rayConfig.RoutingBean.RulesBean(
                    domain = ArrayList(ShieldConfig.MEDIA_PROXY_DOMAINS),
                    network = "udp",
                    port = "443",
                    outboundTag = AppConfig.TAG_BLOCKED,
                ),
            )
        }

        config.routing.rules.add(
            if (hasBlock) 1 else 0,
            V2rayConfig.RoutingBean.RulesBean(
                domain = ArrayList(ShieldConfig.MEDIA_PROXY_DOMAINS),
                outboundTag = proxyTag,
                network = "tcp,udp",
            ),
        )
        return true
    }
}
