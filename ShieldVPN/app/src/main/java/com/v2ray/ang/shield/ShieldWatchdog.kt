package com.v2ray.ang.shield

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.v2ray.ang.util.LogUtil
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Lightweight connectivity watchdog for an active VPN session.
 *
 * It probes real internet reachability every [ShieldConfig.WATCHDOG_INTERVAL_MS]
 * while the tunnel is reported as connected. Two consecutive failures trigger
 * failover. The probe is intentionally short (2.5s) to detect dead tunnels fast.
 */
class ShieldWatchdog(
    private val context: Context,
    private val scope: CoroutineScope,
    private val isConnected: () -> Boolean,
    private val onFailover: () -> Unit,
) {
    var onStartupRotation: (suspend () -> Boolean)? = null

    private var job: Job? = null
    private var consecutiveFailures = 0

    private val endpoints = listOf(
        URL("https://cp.cloudflare.com/generate_204"),
        URL("https://captive.apple.com/hotspot-detect.html"),
        URL("http://${ShieldConfig.HEALTH_HOST}${ShieldConfig.HEALTH_PATH}"),
    )

    fun start() {
        if (job?.isActive == true) return
        consecutiveFailures = 0
        job = scope.launch {
            // Fast startup blockcheck: try up to 3s once quickly; if fails, try preset rotation
            var fastOk = withTimeoutOrNull(3000L) { probeOnce() } == true
            val rotator = onStartupRotation
            if (!fastOk && isConnected() && rotator != null) {
                LogUtil.w(TAG, "startup blockcheck failed; attempting preset rotation...")
                try {
                    fastOk = withTimeoutOrNull(20000L) { rotator.invoke() } == true
                } catch (t: Throwable) {
                    LogUtil.w(TAG, "preset rotation failed: ${t.message}")
                }
            }
            if (!fastOk && isConnected()) {
                LogUtil.w(TAG, "startup blockcheck still failing after attempts")
            }
            while (isActive) {
                delay(ShieldConfig.WATCHDOG_INTERVAL_MS)
                if (!isActive || !isConnected()) continue
                if (ShieldReconnectGuard.isPaused()) {
                    consecutiveFailures = 0
                    val waitMs = ShieldReconnectGuard.remainingMs().coerceAtMost(ShieldConfig.WATCHDOG_INTERVAL_MS)
                    if (waitMs > 0) delay(waitMs)
                    continue
                }
                val ok = withTimeoutOrNull(ShieldConfig.WATCHDOG_PROBE_TIMEOUT_MS) {
                    probeOnce()
                } == true
                if (!isActive || !isConnected()) continue
                if (ShieldReconnectGuard.isPaused()) {
                    consecutiveFailures = 0
                    continue
                }
                if (ok) {
                    if (consecutiveFailures != 0) {
                        LogUtil.i(TAG, "watchdog probe recovered after $consecutiveFailures failures")
                    }
                    consecutiveFailures = 0
                } else {
                    consecutiveFailures++
                    LogUtil.w(TAG, "watchdog probe failed ($consecutiveFailures/${ShieldConfig.WATCHDOG_FAILURES_BEFORE_FAILOVER})")
                    if (consecutiveFailures >= ShieldConfig.WATCHDOG_FAILURES_BEFORE_FAILOVER) {
                        consecutiveFailures = 0
                        LogUtil.w(TAG, "watchdog triggering failover")
                        onFailover()
                    }
                }
            }
        }
    }

    fun stop() {
        job?.cancel()
        job = null
        consecutiveFailures = 0
    }

    fun resetFailures() {
        consecutiveFailures = 0
    }

    fun notifyNetworkHandover(pauseMs: Long = 10_000L) {
        ShieldReconnectGuard.markNetworkHandover(pauseMs)
        resetFailures()
    }

    private suspend fun probeOnce(): Boolean = withContext(Dispatchers.IO) {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            ?: return@withContext false
        val hasVpn = manager.allNetworks.any { network ->
            manager.getNetworkCapabilities(network)
                ?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true
        }
        if (!hasVpn) return@withContext false

        for (endpoint in endpoints) {
            if (!isActive) return@withContext false
            var connection: HttpURLConnection? = null
            try {
                connection = endpoint.openConnection() as? HttpURLConnection ?: continue
                connection.connectTimeout = ShieldConfig.WATCHDOG_PROBE_TIMEOUT_MS.toInt()
                connection.readTimeout = ShieldConfig.WATCHDOG_PROBE_TIMEOUT_MS.toInt()
                connection.instanceFollowRedirects = false
                connection.requestMethod = "GET"
                val code = connection.responseCode
                if (code in 200..299) return@withContext true
            } catch (_: CancellationException) {
                throw CancellationException()
            } catch (t: Throwable) {
                LogUtil.d(TAG, "watchdog endpoint failed: ${t.message}")
            } finally {
                connection?.disconnect()
            }
        }
        false
    }

    companion object {
        private const val TAG = "ShieldWatchdog"
    }
}
