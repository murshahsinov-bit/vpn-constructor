package com.v2ray.ang.shield

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class ShieldAdGateTest {

    @BeforeEach
    fun reset() {
        ShieldAdGate.resetForTest()
    }

    @Test
    fun paidUserNeverSeesAd() {
        val now = 1_000_000L
        assertFalse(ShieldAdGate.shouldShow(isTrial = false, nowMs = now))
        ShieldAdGate.markShown(now)
        assertFalse(ShieldAdGate.shouldShow(isTrial = false, nowMs = now + ShieldAdGate.INTERVAL_MS + 1))
    }

    @Test
    fun trialUserSeesAdOnFirstConnect() {
        assertTrue(ShieldAdGate.shouldShow(isTrial = true, nowMs = 5_000L))
    }

    @Test
    fun trialUserRateLimitedFor15Minutes() {
        val shownAt = 10_000L
        ShieldAdGate.markShown(shownAt)

        // Just before 15 minutes - still blocked
        assertFalse(ShieldAdGate.shouldShow(isTrial = true, nowMs = shownAt + ShieldAdGate.INTERVAL_MS - 1))
        // Exactly at 15 minutes - allowed
        assertTrue(ShieldAdGate.shouldShow(isTrial = true, nowMs = shownAt + ShieldAdGate.INTERVAL_MS))
        // After 15 minutes - allowed
        assertTrue(ShieldAdGate.shouldShow(isTrial = true, nowMs = shownAt + ShieldAdGate.INTERVAL_MS + 60_000))
    }

    @Test
    fun showingAdDoesNotAffectPaidUsers() {
        val shownAt = 20_000L
        ShieldAdGate.markShown(shownAt)
        assertFalse(ShieldAdGate.shouldShow(isTrial = false, nowMs = shownAt + ShieldAdGate.INTERVAL_MS + 1))
        assertTrue(ShieldAdGate.shouldShow(isTrial = true, nowMs = shownAt + ShieldAdGate.INTERVAL_MS + 1))
    }

    @Test
    fun countdownIsThreeSeconds() {
        assertTrue(ShieldAdGate.COUNTDOWN_SEC == 3)
    }
}
