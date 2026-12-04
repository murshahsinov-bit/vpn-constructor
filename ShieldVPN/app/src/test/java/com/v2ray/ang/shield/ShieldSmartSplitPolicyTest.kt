package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldSmartSplitPolicyTest {

    @Test
    fun containsCommonRuBankingAndGovPackages() {
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("ru.sberbankmobile"))
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("com.idamob.tinkoff.android"))
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("ru.yoomoney.app"))
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("ru.gosuslugi.auto"))
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("com.vkontakte.android"))
        assertTrue(ShieldSmartSplitPolicy.shouldBypass("ru.yandex.yandexmaps"))
    }

    @Test
    fun doesNotBypassRandomPackages() {
        assertFalse(ShieldSmartSplitPolicy.shouldBypass("com.example.app"))
        assertFalse(ShieldSmartSplitPolicy.shouldBypass("com.google.android.youtube"))
        assertFalse(ShieldSmartSplitPolicy.shouldBypass(""))
    }
}
