package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldCountryTest {

    private fun server(
        guid: String,
        flag: String,
        country: String,
        ping: Long? = null,
    ) = ShieldServer(
        guid = guid,
        title = "$country · XHTTP",
        subtitle = "TCP",
        flag = flag,
        pingMs = ping,
        country = country,
    )

    @Test
    fun parsesCountryFromRemark() {
        assertEquals("Германия", ShieldRepository.countryOf("Германия · XHTTP 2"))
        assertEquals("США", ShieldRepository.countryOf("США · TCP"))
        assertEquals("Берлин", ShieldRepository.countryOf("Берлин"))
    }

    @Test
    fun removesMarketingAndTagSuffixes() {
        assertEquals("Германия", ShieldRepository.cleanServerName("🔥Join+Telegram:@Farah_VPN 🟣 Германия · XHTTP | [BL]"))
        assertEquals("Великобритания", ShieldRepository.countryOf("🇬🇧 Великобритания · XHTTP 2 | [BL]"))
        assertEquals("США", ShieldRepository.cleanServerName("🌐 | США · TCP"))
    }

    @Test
    fun hidesRawIpsFromServerNames() {
        assertEquals(
            "Сервер",
            ShieldRepository.cleanServerName("Сервер · 31.58.191.93 · XHTTP"),
        )
        assertEquals(
            "Германия",
            ShieldRepository.cleanServerName("🇩🇪 Германия · 84.32.108.7 · TCP 2"),
        )
    }

    @Test
    fun normalizesChineseCountryNamesAndBrands() {
        assertEquals("Эстония", ShieldRepository.cleanServerName("爱沙尼亚 V2CROSS.COM"))
        assertEquals("США", ShieldRepository.cleanServerName("美国 V2CROSS.COM · XHTTP"))
    }

    @Test
    fun stripsFlagFromCountry() {
        assertEquals("Германия", ShieldRepository.countryOf("🇩🇪 Германия · XHTTP"))
        assertEquals("США", ShieldRepository.countryOf("🇺🇸 США · XHTTP 3"))
        assertEquals("Россия", ShieldRepository.countryOf("🇷🇺 Россия · TCP"))
    }

    @Test
    fun detectsRussianNodes() {
        assertTrue(ShieldRepository.isRussian(server("a", "🇷🇺", "Россия")))
        assertTrue(ShieldRepository.isRussian(server("b", "🌐", "Russia")))
        assertTrue(ShieldRepository.isRussian(server("c", "🌐", "РФ")))
        assertFalse(ShieldRepository.isRussian(server("d", "🇩🇪", "Германия")))
    }

    @Test
    fun countryRowKeepsFastestReachableNode() {
        val servers = listOf(
            server("de-1", "🇩🇪", "Германия"),
            server("de-2", "🇩🇪", "Германия"),
            server("us-1", "🇺🇸", "США"),
        )
        val pings = mapOf("de-1" to 120L, "de-2" to 80L, "us-1" to 200L)

        val countries = ShieldRepository.groupCountries(servers, pings)

        assertEquals(listOf("🇩🇪|Германия", "🇺🇸|США"), countries.map { it.key })
        assertEquals("de-2", countries.first().bestGuid)
        assertEquals(80L, countries.first().bestPingMs)
        assertEquals(2, countries.first().serverCount)
    }

    @Test
    fun hidesCountriesWhoseEveryNodeFailed() {
        val servers = listOf(
            server("de-1", "🇩🇪", "Германия"),
            server("us-1", "🇺🇸", "США"),
        )
        val pings = mapOf("de-1" to 90L, "us-1" to Long.MAX_VALUE)

        val countries = ShieldRepository.groupCountries(servers, pings)

        assertEquals(1, countries.size)
        assertEquals("de-1", countries.single().bestGuid)
    }

    @Test
    fun keepsRowsBeforeFirstProbe() {
        val servers = listOf(server("de-1", "🇩🇪", "Германия"))

        val countries = ShieldRepository.groupCountries(servers, emptyMap())

        assertEquals(1, countries.size)
        assertEquals("de-1", countries.single().bestGuid)
        assertEquals(Long.MAX_VALUE, countries.single().bestPingMs)
    }

    @Test
    fun countryGroupsExposeDrilldownByCountryKey() {
        val servers = listOf(
            server("de-1", "🇩🇪", "Германия"),
            server("us-1", "🇺🇸", "США"),
            server("de-2", "🇩🇪", "Германия"),
        )
        val pings = mapOf("de-1" to 210L, "de-2" to 95L, "us-1" to 130L)

        val (countries, byKey) = ShieldRepository.countryGroups(servers, pings)
        val germany = countries.first { it.name == "Германия" }

        assertEquals(2, byKey.size)
        assertEquals(listOf("de-2", "de-1"), byKey[germany.key]?.map { it.guid })
    }

    @Test
    fun countryDrilldownListsItsNodesFastestFirst() {
        val servers = listOf(
            server("de-1", "🇩🇪", "Германия"),
            server("us-1", "🇺🇸", "США"),
            server("de-2", "🇩🇪", "Германия"),
            server("de-3", "🇩🇪", "Германия"),
            server("us-2", "🇺🇸", "США"),
        )
        val pings = mapOf("de-1" to 210L, "de-2" to 95L, "us-1" to 130L)
        val germany = ShieldRepository.groupCountries(servers, pings)
            .first { it.name == "Германия" }

        val nodes = ShieldRepository.serversInCountry(servers, pings, germany)

        assertEquals(listOf("de-2", "de-1", "de-3"), nodes.map { it.guid })
    }

    @Test
    fun countryPickerExcludesRussia() {
        val russia = ShieldCountry("🇷🇺|Россия", "🇷🇺", "Россия", 3, "ru-1", 40L)
        val germany = ShieldCountry("🇩🇪|Германия", "🇩🇪", "Германия", 5, "de-1", 48L)

        assertTrue(russia.isRussian())
        assertFalse(germany.isRussian())
        assertEquals(listOf(germany), listOf(russia, germany).filterNot { it.isRussian() })
    }
}
