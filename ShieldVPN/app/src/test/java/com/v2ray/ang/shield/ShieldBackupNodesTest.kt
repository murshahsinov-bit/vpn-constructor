package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldBackupNodesTest {

    @Test
    fun `backup candidates include canonical raw github url`() {
        val candidates = ShieldRepository.backupNodeCandidates()

        assertTrue(candidates.isNotEmpty())
        assertEquals(
            "https://raw.githubusercontent.com/murshahsinov-bit/tasko-vpn-releases/main/generated/nodes_backup.txt",
            candidates.first(),
        )
    }

    @Test
    fun `device specific candidates rotate shards and keep canonical url last`() {
        val candidates = ShieldRepository.backupNodeCandidates("android-test-device")

        assertEquals(6, candidates.size)
        assertEquals(
            "https://raw.githubusercontent.com/murshahsinov-bit/tasko-vpn-releases/main/generated/nodes_backup.txt",
            candidates.last(),
        )
        assertTrue(candidates.take(5).all { it.contains("/nodes_backup_") && it.endsWith(".txt") })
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
        """.trimIndent()

        val links = ShieldRepository.parseBackupNodeLinks(text)

        assertEquals(4, links.size)
        assertTrue(links[0].startsWith("vless://"))
        assertTrue(links[1].startsWith("vmess://"))
        assertTrue(links[2].startsWith("trojan://"))
        assertTrue(links[3].startsWith("ss://"))
    }

    @Test
    fun `unsupported backup lines are ignored`() {
        assertFalse(ShieldRepository.isSupportedBackupLink("https://example.com/sub.txt"))
        assertFalse(ShieldRepository.isSupportedBackupLink("clash://profile"))
        assertTrue(ShieldRepository.isSupportedBackupLink("hy2://pass@example.com:443"))
    }
}
