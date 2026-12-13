package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldBackupNodesTest {

    @Test
    fun `backup candidates include jsdelivr bundle url`() {
        val candidates = ShieldRepository.backupNodeCandidates()

        assertTrue(candidates.isNotEmpty())
        assertEquals(
            "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated/bundle.json",
            candidates.first(),
        )
        assertTrue(candidates.any { it.contains("raw.githubusercontent.com") && it.endsWith("/bundle.json") })
    }

    @Test
    fun `device specific candidates keep bundle mirrors`() {
        val candidates = ShieldRepository.backupNodeCandidates("android-test-device")

        // 4-step cascade: jsDelivr, GitHub Raw, Telegram web preview, Pages/Workers reserve.
        assertTrue(candidates.size >= 4)
        assertTrue(candidates.first().contains("cdn.jsdelivr.net"))
        assertTrue(candidates.any { it.contains("raw.githubusercontent.com") })
        assertTrue(candidates.any { it.contains("t.me/s/") })
        assertTrue(candidates.any { it.contains("pages.dev") || it.contains("workers.dev") })
        assertEquals(candidates.toSet().size, candidates.size)
    }

    @Test
    fun `device specific candidates are stable for the same device id`() {
        val first = ShieldRepository.backupNodeCandidates("android-test-device")
        val second = ShieldRepository.backupNodeCandidates("android-test-device")

        assertEquals(first, second)
    }

    @Test
    fun `parseBackupNodeLinks keeps supported links and ignores comments`() {
        val text = """
            # backup
            vless://uuid@example.com:443?security=reality#A
            vmess://eyJhZGQiOiIxLjEuMS4xIn0=
            
            https://example.com/subscription
            trojan://pass@example.com:443#B
            ss://YWVzLTI1Ni1nY206cGFzc0BleGFtcGxlLmNvbTo4Mzg4#C
            wireguard://cHJpdmF0ZQ==@162.159.192.1:2408?publickey=abc&reserved=1,2,3#W
        """.trimIndent()

        val links = ShieldRepository.parseBackupNodeLinks(text)

        assertEquals(5, links.size)
        assertTrue(links[0].startsWith("vless://"))
        assertTrue(links[1].startsWith("vmess://"))
        assertTrue(links[2].startsWith("trojan://"))
        assertTrue(links[3].startsWith("ss://"))
        assertTrue(links[4].startsWith("wireguard://"))
    }

    @Test
    fun `unsupported backup lines are ignored`() {
        assertFalse(ShieldRepository.isSupportedBackupLink("https://example.com/sub.txt"))
        assertFalse(ShieldRepository.isSupportedBackupLink("clash://profile"))
        assertTrue(ShieldRepository.isSupportedBackupLink("hy2://pass@example.com:443"))
        assertTrue(ShieldRepository.isSupportedBackupLink("wireguard://abc@1.1.1.1:2408?publickey=x"))
    }

    @Test
    fun `decodeBootstrapBundle extracts links and validates checksum`() {
        val payloadJson = """{"v":1,"updated_at":"2026-01-01T00:00:00Z","links":["vless://a#A","wireguard://k@1.1.1.1:2408?publickey=p&reserved=1,2,3#W"],"incy":["vless://a#A"],"emergency_bridges":[]}"""
        val raw = payloadJson.toByteArray(Charsets.UTF_8)
        val key = "TASKO-BUNDLE-2026".toByteArray(Charsets.UTF_8)
        val xored = ByteArray(raw.size) { i -> (raw[i].toInt() xor key[i % key.size].toInt()).toByte() }
        val b64 = java.util.Base64.getEncoder().encodeToString(xored)
        val checksum = java.security.MessageDigest.getInstance("SHA-256").digest(raw).joinToString("") { "%02x".format(it) }
        val bundle = """{"v":1,"alg":"xor-b64-sha256","checksum":"$checksum","payload":"$b64"}"""

        val links = ShieldRepository.decodeBootstrapBundle(bundle)

        assertEquals(2, links.size)
        assertTrue(links[0].startsWith("vless://"))
        assertTrue(links[1].startsWith("wireguard://"))
    }
}
