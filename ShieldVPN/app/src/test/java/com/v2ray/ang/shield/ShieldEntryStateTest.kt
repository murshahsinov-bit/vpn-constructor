package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** The app now starts at the activation screen: there is no account gate. */
class ShieldEntryStateTest {

    @Test
    fun firstFrameNeedsActivation() {
        val initial = ShieldUiState()
        assertTrue(initial.needsActivation)
        assertNull(initial.license)
        assertNull(initial.licenseMessage)
        assertFalse(initial.licenseBusy)
        assertNull(initial.failure)
    }

    @Test
    fun aFailedConnectionKeepsOneTypedReason() {
        val failed = ShieldUiState(
            status = ShieldStatus.Error,
            failure = ShieldFailure.Permission,
        )
        assertEquals(ShieldStatus.Error, failed.status)
        assertEquals(ShieldFailure.Permission, failed.failure)
        assertEquals(5, ShieldFailure.entries.size)
    }

    @Test
    fun aLicensedStateLeavesTheActivationScreen() {
        val info = ShieldLicenseInfo(
            token = "SVS1.eyJ2IjoxLCJleHAiOjE3OTk5OTk5OTl9.c2lnbmF0dXJl",
            plan = "m1",
            device = "android",
            expiresAt = System.currentTimeMillis() / 1000L + 86_400,
            trial = false,
        )
        val licensed = ShieldUiState(license = info, needsActivation = false)
        assertTrue(licensed.license?.isActive == true)
        assertFalse(licensed.needsActivation)
    }
}
