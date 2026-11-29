package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.File

/** Регрессия дефолтного RU split: российские сервисы идут напрямую, остальное — в туннель. */
class ShieldRoutingPresetTest {

    @Test
    fun russiaPresetHasDirectRuRulesAndFinalProxyRule() {
        val asset = File("src/main/assets/custom_routing_white_russia").readText()
        assertTrue(asset.contains("\"geoip:ru\""))
        assertTrue(asset.contains("\"geosite:category-ru\""))
        assertTrue(asset.contains("\"outboundTag\": \"direct\""))
        val tail = asset.substringAfterLast("\"outboundTag\"")
        assertTrue(tail.contains("proxy"))
        assertTrue(asset.contains("\"port\": \"0-65535\""))
    }
}
