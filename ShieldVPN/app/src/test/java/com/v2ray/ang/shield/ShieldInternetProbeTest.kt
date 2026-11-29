package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldInternetProbeTest {

    @Test
    fun accepts204AndOther2xx() {
        assertTrue(ShieldInternetProbe.isSuccessful(204))
        assertTrue(ShieldInternetProbe.isSuccessful(200))
        assertTrue(ShieldInternetProbe.isSuccessful(299))
    }

    @Test
    fun rejectsRedirectsErrorsAndMissingResponse() {
        listOf(null, 100, 301, 302, 403, 404, 500, 503).forEach { code ->
            assertFalse(ShieldInternetProbe.isSuccessful(code), "code=$code")
        }
    }
}
