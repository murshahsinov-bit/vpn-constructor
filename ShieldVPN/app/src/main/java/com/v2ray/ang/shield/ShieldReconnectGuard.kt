package com.v2ray.ang.shield

import java.util.concurrent.atomic.AtomicLong

/**
 * Coordinates reconnect triggers between NetworkMonitor handover and
 * ShieldWatchdog failover to avoid double Xray restarts during Wi-Fi<->LTE.
 */
object ShieldReconnectGuard {
    private val pauseUntilMs = AtomicLong(0L)

    fun markNetworkHandover(pauseMs: Long = 10_000L) {
        val until = System.currentTimeMillis() + pauseMs.coerceAtLeast(0L)
        pauseUntilMs.accumulateAndGet(until) { prev, next -> maxOf(prev, next) }
    }

    fun isPaused(nowMs: Long = System.currentTimeMillis()): Boolean = nowMs < pauseUntilMs.get()

    fun remainingMs(nowMs: Long = System.currentTimeMillis()): Long =
        (pauseUntilMs.get() - nowMs).coerceAtLeast(0L)

    fun clear() {
        pauseUntilMs.set(0L)
    }
}
