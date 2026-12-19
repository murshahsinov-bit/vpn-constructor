package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldLicenseTest {

    private val token = "SVS1.eyJ2IjoxLCJleHAiOjE3OTk5OTk5OTl9.c2lnbmF0dXJl"

    @Test
    fun extractsTokenFromEveryLinkShape() {
        val link = "https://murshahsinov-bit.github.io/vpn-constructor/site/activate/$token"
        val deepLink = "taskovpn://activate?token=$token"
        val legacyDeepLink = "shieldvpn://activate?token=$token"
        val message = "Ваша ссылка: $link — откройте её"

        assertEquals(token, ShieldLicense.extractToken(link))
        assertEquals(token, ShieldLicense.extractToken(deepLink))
        assertEquals(token, ShieldLicense.extractToken(legacyDeepLink))
        assertEquals(token, ShieldLicense.extractToken(message))
        assertEquals(token, ShieldLicense.extractToken("  $token  "))
    }

    @Test
    fun panelUsesCloudflareHosts() {
        assertTrue(ShieldConfig.PANEL_FALLBACK_HOSTS.isNotEmpty())
        // Cascade: CUSTOM_API_DOMAIN (when set) is first; workers.dev is canonical; jsdelivr is static fallback.
        val urls = ShieldConfig.PANEL_API_BASE_URLS
        assertTrue(urls.contains("https://taskovpn-edge.tabasaranbusinessman.workers.dev"))
        assertTrue(urls.contains("https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main"))
        val custom = ShieldConfig.CUSTOM_API_DOMAIN.trim().removeSuffix("/")
        if (custom.isNotBlank()) {
            assertEquals(custom, urls.first())
        } else {
            // No custom domain configured yet -> workers.dev is first.
            assertEquals("https://taskovpn-edge.tabasaranbusinessman.workers.dev", urls.first())
        }
        // jsdelivr static fallback must come after workers.dev in the cascade.
        val workerIdx = urls.indexOf("https://taskovpn-edge.tabasaranbusinessman.workers.dev")
        val jsdelivrIdx = urls.indexOf("https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main")
        assertTrue(workerIdx >= 0 && jsdelivrIdx > workerIdx)
        assertTrue(
            urls.all {
                it.contains(".pages.dev") ||
                    it.contains(".workers.dev") ||
                    it.contains("cdn.jsdelivr.net") ||
                    it.startsWith("http://127.0.0.1") ||
                    it.startsWith("http://localhost") ||
                    it.startsWith("https://")
            },
        )
    }

    @Test
    fun rejectsInputWithoutToken() {
        assertTrue(ShieldLicense.extractToken("").isEmpty())
        assertTrue(ShieldLicense.extractToken("https://example.test/activate/nope").isEmpty())
        assertTrue(ShieldLicense.extractToken("SVS1.broken").isEmpty())
    }

    @Test
    fun daysLeftRoundsUpAndExpires() {
        val now = System.currentTimeMillis() / 1000L
        val active = ShieldLicenseInfo(token, "trial", "android", now + 3 * 86_400 - 60, true)
        val expired = ShieldLicenseInfo(token, "m1", "android", now - 1, false)

        assertEquals(3, active.daysLeft)
        assertTrue(active.isActive)
        assertEquals(0, expired.daysLeft)
        assertFalse(expired.isActive)
    }

    @Test
    fun planTitlesCoverKnownPlans() {
        val now = System.currentTimeMillis() / 1000L
        fun info(plan: String) = ShieldLicenseInfo(token, plan, "android", now + 86_400, false)

        assertEquals("Пробный период", info(ShieldLicense.PLAN_TRIAL).planTitle())
        assertEquals("1 месяц", info("m1").planTitle())
        assertEquals("3 месяца", info("m3").planTitle())
        assertEquals("12 месяцев", info("m12").planTitle())
        assertEquals("Подписка", info("unknown").planTitle())
    }

    @Test
    fun rejectsOnlyPanelRefusal() {
        val forbidden = ShieldLicense.LicenseServerException(403, "forbidden")
        val serverError = ShieldLicense.LicenseServerException(500, "boom")
        val offline = java.io.IOException("timeout")

        assertTrue(ShieldLicense.isRejected(forbidden))
        assertFalse(ShieldLicense.isRejected(serverError))
        assertFalse(ShieldLicense.isRejected(offline))
        assertFalse(ShieldLicense.isRejected(null))
    }
}
