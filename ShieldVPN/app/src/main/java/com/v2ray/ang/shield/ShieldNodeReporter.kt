package com.v2ray.ang.shield

import com.v2ray.ang.util.LogUtil
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Silent crowdsourced node health report.
 * Never throws into caller flow; failures are ignored.
 * Includes local anti-spam throttle so generate_204 checks don't flood backend.
 */
object ShieldNodeReporter {
    private const val TAG = "ShieldNodeReport"
    private const val MIN_REPORT_INTERVAL_MS = 10 * 60 * 1000L // 10 minutes (anti-spam throttle)
    private val lastSentAt = ConcurrentHashMap<String, Long>()

    private fun shouldSend(node: String, ok: Boolean): Boolean {
        val key = "${node.trim()}|${if (ok) "ok" else "bad"}"
        val now = System.currentTimeMillis()
        val prev = lastSentAt[key] ?: 0L
        if (now - prev < MIN_REPORT_INTERVAL_MS) return false
        lastSentAt[key] = now
        // keep map bounded
        if (lastSentAt.size > 256) {
            val cutoff = now - MIN_REPORT_INTERVAL_MS * 2
            lastSentAt.entries.removeIf { it.value < cutoff }
        }
        return true
    }

    fun reportAsync(
        scope: CoroutineScope,
        node: String?,
        ok: Boolean,
        latencyMs: Long? = null,
        reason: String? = null,
    ) {
        val target = node?.trim().orEmpty()
        if (target.isBlank()) return
        if (!shouldSend(target, ok)) return
        scope.launch(Dispatchers.IO) {
            runCatching { report(target, ok, latencyMs, reason) }
        }
    }

    suspend fun report(node: String?, ok: Boolean, latencyMs: Long? = null, reason: String? = null) {
        val target = node?.trim().orEmpty()
        if (target.isBlank()) return
        withContext(Dispatchers.IO) {
            val payload = JSONObject().apply {
                put("node", target)
                put("ok", ok)
                if (latencyMs != null && latencyMs >= 0) put("latency_ms", latencyMs)
                if (!reason.isNullOrBlank()) put("reason", reason.take(120))
                put("source", "android-watchdog")
            }.toString()
            for (base in ShieldConfig.PANEL_API_BASE_URLS.take(3)) {
                var conn: HttpURLConnection? = null
                try {
                    conn = URL("${base.trimEnd('/')}/api/node-report").openConnection() as HttpURLConnection
                    conn.connectTimeout = 2500
                    conn.readTimeout = 2500
                    conn.requestMethod = "POST"
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    conn.setRequestProperty("Accept", "application/json")
                    conn.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
                    val code = conn.responseCode
                    if (code in 200..299) return@withContext
                } catch (t: Throwable) {
                    LogUtil.d(TAG, "report failed via $base: ${t.message}")
                } finally {
                    conn?.disconnect()
                }
            }
        }
    }
}
