package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/**
 * The `tg://proxy` link is the only contract with Telegram: a broken parameter
 * order or an unencoded secret silently makes Telegram ignore the proxy.
 */
class ShieldTelegramTest {

    @Test
    fun `link carries server port and secret`() {
        val proxy = TelegramProxy(
            server = "haven.tealbriar.xyz",
            port = 8443,
            secret = "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
        )

        assertEquals(
            "tg://proxy?server=haven.tealbriar.xyz&port=8443" +
                "&secret=ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275",
            proxy.link,
        )
    }

    @Test
    fun `link encodes unsafe characters`() {
        val proxy = TelegramProxy("my server.example", 443, "ee16")

        assertTrue(proxy.link.startsWith("tg://proxy?server=my+server.example&port=443"))
    }

    @Test
    fun `secret validation follows mtproto lengths`() {
        assertTrue(TelegramProxy.isSecret("ee161a50ae8c2609a3df6daa30ca2dfb"))
        assertTrue(TelegramProxy.isSecret("DD161A50AE8C2609A3DF6DAA30CA2DFB"))
        assertFalse(TelegramProxy.isSecret(""))
        assertFalse(TelegramProxy.isSecret("zzzzzzzzzzzzzzzz"))
        assertFalse(TelegramProxy.isSecret("ee16"))
    }

    @Test
    fun `proxy validity requires a sane port`() {
        val secret = "ee161a50ae8c2609a3df6daa30ca2dfb"

        assertTrue(TelegramProxy("node.example", 443, secret).isValid())
        assertFalse(TelegramProxy("node.example", 0, secret).isValid())
        assertFalse(TelegramProxy("node.example", 70000, secret).isValid())
        assertFalse(TelegramProxy("", 443, secret).isValid())
    }

    @Test
    fun `plan prefers a reachable proxy over the tunnel`() {
        val proxy = TelegramProxy("node.example", 443, "ee161a50ae8c2609a3df6daa30ca2dfb")

        assertTrue(ShieldTelegram.plan(false, proxy, false) is ShieldTelegramPlan.NotInstalled)
        val useProxy = ShieldTelegram.plan(true, proxy, true)
        assertTrue(useProxy is ShieldTelegramPlan.UseProxy)
        assertEquals(proxy, (useProxy as ShieldTelegramPlan.UseProxy).proxy)
        assertTrue(ShieldTelegram.plan(true, null, true) is ShieldTelegramPlan.VpnReady)
        assertTrue(ShieldTelegram.plan(true, null, false) is ShieldTelegramPlan.NeedsVpn)
    }

    @Test
    fun `bundled fallback is valid and unique`() {
        val bundled = ShieldTelegram.bundled()

        assertTrue(bundled.isNotEmpty())
        assertTrue(bundled.all { it.isValid() })
        assertEquals(bundled.size, bundled.map { it.server to it.port }.toSet().size)
    }
}
