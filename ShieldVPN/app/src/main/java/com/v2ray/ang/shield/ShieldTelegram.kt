package com.v2ray.ang.shield

import android.content.Context
import android.content.Intent
import android.net.Uri
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.util.LogUtil
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * One MTProto proxy from the shared catalogue.
 *
 * Telegram understands `tg://proxy?server=…&port=…&secret=…`: it applies the
 * proxy to its own traffic only, so the rest of the phone keeps working as
 * before. The link is built here (not in the UI) so the same encoding is used by
 * the "ours" servers and the public catalogue alike.
 */
data class TelegramProxy(
    val server: String,
    val port: Int,
    val secret: String,
    val ours: Boolean = false,
) {

    val link: String
        get() = "tg://proxy?server=" + encode(server) +
            "&port=" + port +
            "&secret=" + encode(secret)

    fun isValid(): Boolean = server.isNotBlank() && port in 1..65535 && isSecret(secret)

    fun toJson(): JSONObject = JSONObject()
        .put("server", server)
        .put("port", port)
        .put("secret", secret)
        .put("ours", ours)

    companion object {

        private fun encode(value: String): String = URLEncoder.encode(value, "UTF-8")

        /**
         * Public catalogues use two shapes: 16–128 hex characters (long FakeTLS
         * secrets include a hex-encoded SNI) and base64 for 16 or 32 raw bytes.
         * A 22/43-character unpadded base64 value is the only accepted form.
         */
        private val HEX_SECRET_RE = Regex("^[0-9a-fA-F]{16,128}$")
        private val B64_SECRET_RE = Regex("^[A-Za-z0-9+/_-]{21,44}={0,2}$")

        fun isSecret(value: String): Boolean {
            val clean = value.trim()
            if (HEX_SECRET_RE.matches(clean)) return true
            if (!B64_SECRET_RE.matches(clean)) return false
            val unpadded = clean.trimEnd('=')
            return unpadded.length in setOf(22, 43) && '=' !in unpadded
        }

        fun fromJson(raw: JSONObject): TelegramProxy? {
            val server = raw.optString("server").trim()
            val secret = raw.optString("secret").trim()
            val port = raw.optInt("port", 0)
            val proxy = TelegramProxy(server, port, secret, raw.optBoolean("ours"))
            return proxy.takeIf { it.isValid() }
        }
    }
}

/**
 * Telegram startup without a third-party client.
 *
 * The cheapest way to get Telegram through a proxy is Telegram's own MTProto
 * proxy: traffic leaves the phone through [TelegramProxy] and our VLESS servers
 * are not touched at all. Only when every proxy is unreachable the app falls
 * back to the full tunnel, which always works but costs server capacity.
 *
 * Everything that can be done on the phone is done on the phone: the catalogue
 * is cached for six hours, the reachability race runs locally and the bundled
 * list is used when the panel is asleep. That keeps the worker quiet.
 */
object ShieldTelegram {

    private const val TAG = "ShieldVPN"
    private const val PREF_CACHE = "shield_telegram_proxies"
    private const val PREF_CACHE_AT = "shield_telegram_proxies_at"

    /** The catalogue rotates its secrets hourly; six hours is a safe offline copy. */
    private const val CACHE_TTL_MS = 6L * 60 * 60 * 1000

    private const val CONNECT_TIMEOUT_MS = 8_000
    private const val READ_TIMEOUT_MS = 8_000
    private const val PROBE_TIMEOUT_MS = 2_200
    private const val PROBE_PARALLELISM = 4
    private const val PROBE_COUNT = 8

    const val TELEGRAM_PACKAGE = "org.telegram.messenger"
    const val TELEGRAM_STORE_URL = "https://telegram.org/dl/android"

    /** Official client first, then the popular forks that also accept `tg://proxy`. */
    private val TELEGRAM_PACKAGES = listOf(
        TELEGRAM_PACKAGE,
        "org.telegram.messenger.web",
        "org.telegram.plus",
        "org.thunderdog.challegram",
    )

    /**
     * Last-resort servers from the public catalogue, verified when this build was
     * made. They only matter on a cold start without network: the panel list and
     * the cache both win as soon as they are available.
     */
    private val BUNDLED: List<TelegramProxy> = listOf(
        TelegramProxy("haven.tealbriar.xyz", 8443, "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275", true),
        TelegramProxy("phoenix.tealbriar.xyz", 8443, "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275", true),
        TelegramProxy("pine.tealbriar.xyz", 8443, "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275", true),
        TelegramProxy("saturn.tealbriar.xyz", 8443, "ee161a50ae8c2609a3df6daa30ca2dfb9f786170692e6f7a6f6e2e7275", true),
    )

    // ------------------------------------------------------------------- device

    fun isInstalled(context: Context): Boolean = installedPackage(context) != null

    fun installedPackage(context: Context): String? =
        TELEGRAM_PACKAGES.firstOrNull {
            context.packageManager.getLaunchIntentForPackage(it) != null
        }

    fun launchIntent(context: Context): Intent? {
        val pkg = installedPackage(context) ?: return null
        return context.packageManager.getLaunchIntentForPackage(pkg)
            ?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    fun proxyIntent(context: Context, proxy: TelegramProxy): Intent? {
        val pkg = installedPackage(context) ?: return null
        return Intent(Intent.ACTION_VIEW, Uri.parse(proxy.link))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            .setPackage(pkg)
    }

    fun storeIntent(): Intent =
        Intent(Intent.ACTION_VIEW, Uri.parse(TELEGRAM_STORE_URL))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    // ------------------------------------------------------------------ catalog

    fun bundled(): List<TelegramProxy> = BUNDLED

    /**
     * One-tap plan. A reachable MTProto proxy from the combiner always wins:
     * Telegram applies it to its own traffic and the rest of the phone keeps
     * using the VPN tunnel as usual. The tunnel is only raised when no proxy
     * answers, so the user never has to enter proxy settings by hand.
     */
    fun plan(
        isInstalled: Boolean,
        proxy: TelegramProxy?,
        vpnConnected: Boolean,
    ): ShieldTelegramPlan = when {
        !isInstalled -> ShieldTelegramPlan.NotInstalled
        proxy != null -> ShieldTelegramPlan.UseProxy(proxy)
        vpnConnected -> ShieldTelegramPlan.VpnReady
        else -> ShieldTelegramPlan.NeedsVpn
    }

    fun cached(): List<TelegramProxy> {
        val raw = MmkvManager.decodeSettingsString(PREF_CACHE).orEmpty()
        if (raw.isBlank()) return emptyList()
        return runCatching { parseArray(JSONArray(raw)) }.getOrDefault(emptyList())
    }

    /**
     * Returns the proxy list in this order: fresh cache, panel, stale cache,
     * bundled. Blocking: call from [kotlinx.coroutines.Dispatchers.IO].
     */
    fun load(): List<TelegramProxy> {
        val cachedAt = MmkvManager.decodeSettingsLong(PREF_CACHE_AT, 0L)
        val cached = cached()
        if (cached.isNotEmpty() && System.currentTimeMillis() - cachedAt < CACHE_TTL_MS) {
            return cached
        }
        val remote = runCatching { fetch() }.getOrElse { error ->
            LogUtil.d(TAG, "telegram catalog unavailable: ${error.message}")
            emptyList()
        }
        if (remote.isNotEmpty()) {
            store(remote)
            return remote
        }
        if (cached.isNotEmpty()) return cached
        return BUNDLED
    }

    /**
     * Parallel TCP-connect race. The winner is the proxy with the lowest
     * measured latency, not merely the first thread that happened to finish.
     * A full MTProto handshake is not possible before Telegram itself connects,
     * so a fast TCP check is the best non-invasive signal. The probe is
     * injectable so JVM tests can rank without touching the network.
     */
    fun bestReachable(
        proxies: List<TelegramProxy>,
        probe: (TelegramProxy) -> Long = { probeLatency(it) },
    ): TelegramProxy? {
        if (proxies.isEmpty()) return null
        val candidates = proxies.take(PROBE_COUNT)
        val pool = Executors.newFixedThreadPool(minOf(PROBE_PARALLELISM, candidates.size))
        return try {
            val tasks = candidates.map { proxy ->
                pool.submit<Pair<TelegramProxy, Long>> {
                    proxy to runCatching { probe(proxy) }.getOrDefault(Long.MAX_VALUE)
                }
            }
            tasks.asSequence()
                .mapNotNull { task -> runCatching { task.get(6, TimeUnit.SECONDS) }.getOrNull() }
                .filter { it.second != Long.MAX_VALUE }
                .minByOrNull { it.second }
                ?.first
        } finally {
            pool.shutdownNow()
        }
    }

    /** Kept for older callers; it now also picks the fastest, not the first. */
    fun firstReachable(proxies: List<TelegramProxy>): TelegramProxy? = bestReachable(proxies)

    // ----------------------------------------------------------------- internal

    private fun probeLatency(proxy: TelegramProxy): Long {
        val start = System.nanoTime()
        Socket().use { socket ->
            socket.connect(InetSocketAddress(proxy.server, proxy.port), PROBE_TIMEOUT_MS)
        }
        return maxOf(1L, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start))
    }

    private fun store(proxies: List<TelegramProxy>) {
        val array = JSONArray()
        proxies.forEach { array.put(it.toJson()) }
        MmkvManager.encodeSettings(PREF_CACHE, array.toString())
        MmkvManager.encodeSettings(PREF_CACHE_AT, System.currentTimeMillis())
    }

    private fun fetch(): List<TelegramProxy> {
        var lastError: IOException? = null
        for (base in ShieldConfig.PANEL_API_BASE_URLS) {
            val url = URL("$base/api/telegram/proxies")
            var attempt = 0
            while (true) {
                val connection = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = CONNECT_TIMEOUT_MS
                    readTimeout = READ_TIMEOUT_MS
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "ShieldVPN-Android")
                }
                try {
                    val code = connection.responseCode
                    // Netrun free sleeps the worker: the first request warms it up.
                    if (code == 503 && attempt < 1) {
                        attempt++
                        Thread.sleep(1_500)
                        continue
                    }
                    if (code !in 200..299) throw IOException("HTTP $code")
                    val text = connection.inputStream.bufferedReader().use { it.readText() }
                    return parseArray(JSONObject(text).optJSONArray("proxies") ?: JSONArray())
                } catch (error: IOException) {
                    lastError = error
                    break
                } finally {
                    connection.disconnect()
                }
            }
        }
        throw lastError ?: IOException("telegram catalogue unavailable")
    }

    private fun parseArray(array: JSONArray): List<TelegramProxy> {
        val result = ArrayList<TelegramProxy>(array.length())
        for (index in 0 until array.length()) {
            val item = array.optJSONObject(index) ?: continue
            TelegramProxy.fromJson(item)?.let { result.add(it) }
        }
        return result
    }
}

/** What the app should do after the user asked for Telegram. */
sealed class ShieldTelegramPlan {
    /** A reachable combiner proxy was found: hand it to Telegram via `tg://proxy`. */
    data class UseProxy(val proxy: TelegramProxy) : ShieldTelegramPlan()

    /** No proxy answered and the tunnel is already up: open the client as-is. */
    object VpnReady : ShieldTelegramPlan()

    /** The tunnel is down: connect it, then open Telegram automatically. */
    object NeedsVpn : ShieldTelegramPlan()

    /** Telegram itself is missing from the phone. */
    object NotInstalled : ShieldTelegramPlan()
}
