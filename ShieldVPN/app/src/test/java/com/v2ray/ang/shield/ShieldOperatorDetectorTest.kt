package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldOperatorDetectorTest {

    @Test
    fun normalizesPlmnFromTelephonyFormats() {
        assertEquals("250-01", ShieldOperatorDetector.normalizePlmn("250-01"))
        assertEquals("250-01", ShieldOperatorDetector.normalizePlmn("25001"))
        assertEquals("250-99", ShieldOperatorDetector.normalizePlmn("250 99"))
        assertEquals("", ShieldOperatorDetector.normalizePlmn("unknown"))
        assertEquals("", ShieldOperatorDetector.normalizePlmn(null))
    }

    @Test
    fun mapsRussianOperators() {
        assertEquals("МТС", ShieldOperatorDetector.operatorName("25001"))
        assertEquals("МегаФон", ShieldOperatorDetector.operatorName("250-02"))
        assertEquals("Билайн", ShieldOperatorDetector.operatorName("250-99"))
        assertEquals("t2 / Tele2", ShieldOperatorDetector.operatorName("250-20"))
        assertEquals("Другой оператор", ShieldOperatorDetector.operatorName("310-260"))
    }

    @Test
    fun operatorDomainsIncludeOperatorSniAndSharedWhitelist() {
        val domains = ShieldOperatorDetector.operatorDomains("250-01")

        assertTrue(domains.contains("yandex.ru"))
        assertTrue(domains.contains("gosuslugi.ru"))
        assertTrue(domains.contains("vk.com"))
        assertEquals(domains.size, domains.distinct().size)
    }

    @Test
    fun subscriptionUrlCarriesNormalizedOperator() {
        val withOperator = ShieldConfig.licenseSubscriptionUrl("TESTTOKEN", "250-01")
        val withoutOperator = ShieldConfig.licenseSubscriptionUrl("TESTTOKEN")

        assertTrue(withOperator.contains("operator=250-01"))
        assertTrue(withOperator.contains("/sub/TESTTOKEN"))
        assertTrue(!withoutOperator.contains("operator="))
    }
}
