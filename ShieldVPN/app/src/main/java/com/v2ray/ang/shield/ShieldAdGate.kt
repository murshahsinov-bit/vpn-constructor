package com.v2ray.ang.shield

/**
 * Gate for showing a sponsor interstitial before VPN connect on trial/free tariff.
 *
 * Rules (per product spec):
 * - Show ONLY when [isTrial] is true.
 * - No more than once per [INTERVAL_MS] (15 minutes).
 * - Paid subscriptions ([isTrial] == false) never see ads.
 */
object ShieldAdGate {

    const val INTERVAL_MS: Long = 15 * 60 * 1000L
    const val COUNTDOWN_SEC: Int = 3

    @Volatile
    private var lastShownAtMs: Long = 0L

    fun shouldShow(isTrial: Boolean, nowMs: Long = System.currentTimeMillis()): Boolean {
        if (!isTrial) return false
        val last = lastShownAtMs
        return last == 0L || nowMs - last >= INTERVAL_MS
    }

    fun markShown(nowMs: Long = System.currentTimeMillis()) {
        lastShownAtMs = nowMs
    }

    /** Visible for tests only. */
    fun resetForTest() {
        lastShownAtMs = 0L
    }
}
