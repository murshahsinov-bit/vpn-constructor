package com.v2ray.ang.shield

import com.v2ray.ang.AngApplication
import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.SubscriptionUpdateResult
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.dto.entities.SubscriptionItem
import com.v2ray.ang.handler.AngConfigManager
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.handler.SubscriptionUpdater
import com.v2ray.ang.util.LogUtil
import org.json.JSONObject
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStream
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URL
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import javax.net.ssl.SNIHostName
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/** One row of the server picker. */
data class ShieldServer(
    val guid: String,
    val title: String,
    val subtitle: String,
    /** Country emoji extracted from the subscription title, "🌐" when unknown. */
    val flag: String = "🌐",
    /** Last measured latency in milliseconds, null while it has not been probed. */
    val pingMs: Long? = null,
    /** Country name without the protocol suffix: "Германия" for "Германия · XHTTP". */
    val country: String = "",
    /** Connection details revealed only on a long press in the server picker. */
    val address: String = "",
    val port: String = "",
    val sni: String = "",
)

/** One country row of the picker: the best reachable node of that country. */
data class ShieldCountry(
    val key: String,
    val flag: String,
    val name: String,
    val serverCount: Int,
    val bestGuid: String,
    val bestPingMs: Long,
)

/** The country picker never offers Russian nodes inside Auto. */
fun ShieldCountry.isRussian(): Boolean =
    flag == "🇷🇺" || name.equals("Россия", ignoreCase = true) ||
        name.equals("РФ", ignoreCase = true) || name.equals("Russia", ignoreCase = true)


/**
 * All storage / network work for the branded client.
 *
 * Every function here blocks (MMKV, HTTP, sockets), so callers must run them on
 * [kotlinx.coroutines.Dispatchers.IO].
 */
object ShieldRepository {

    private const val TAG = "ShieldVPN"

    /** Xray's SOCKS inbound binds IPv4 loopback only. */
    private const val LOOPBACK_HOST = "127.0.0.1"

    /**
     * Makes sure the licensed subscription exists and its profiles are imported.
     *
     * @param forceRefresh re-download even when profiles are already stored.
     * @param failOnRefreshError report a refused/empty download instead of silently
     *   falling back to the cached list. Background syncs leave it off so an
     *   offline start can still use the last known nodes.
     * @return number of profiles available for the subscription.
     */
    @Synchronized
    fun ensureSubscription(
        forceRefresh: Boolean = false,
        failOnRefreshError: Boolean = false,
    ): Int {
        // Xray cannot start without the geo databases, so unpack them before any
        // core launch. Cheap: they are only copied on the very first run.
        ShieldGeoAssets.ensure(AngApplication.application)
        // Best-effort: refresh remote anti-DPI presets (no APK rebuild). Offline => cached/defaults.
        runCatching { refreshDpiPresets() }.onFailure { LogUtil.w(TAG, "dpi presets refresh skipped: ${it.message}") }

        // The panel is asked with the signed licence token only. There is no
        // account login in the app: the activation link from the bot is the only
        // credential, so a missing licence must never fall back to `?user=`.
        // The panel is asked with the signed licence token only. There is no
        // account login in the app: the activation link from the bot is the only
        // credential, so a missing licence must never fall back to `?user=`.
        val license = ShieldLicense.cached()
        val appFeedUrl = ShieldPrefs.appFeedUrl()?.trim().orEmpty()
        val appSession = ShieldPrefs.appSessionToken()?.trim().orEmpty()
        val appActive = appSession.isNotBlank() && (ShieldPrefs.appExpiresAt() <= 0L || ShieldPrefs.appExpiresAt() > (System.currentTimeMillis() / 1000L))
        if (license != null && !license.isActive && !appActive) {
            error("Срок доступа истёк. Продлите подписку в профиле.")
        }
        // Operator-aware Auto: подсказка по IP/ASN от панели, затем PLMN SIM после opt-in.
        val detectedPlmn = ShieldOperatorDetector.detectByNetwork(AngApplication.application)
            .ifBlank {
                if (ShieldPrefs.isOperatorOptIn()) {
                    ShieldOperatorDetector.detect(AngApplication.application)
                } else {
                    ""
                }
            }
        if (detectedPlmn.isNotBlank()) ShieldPrefs.setOperatorPlmn(detectedPlmn)
        val operatorPlmn = ShieldPrefs.operatorPlmn().ifBlank { detectedPlmn }
        val subscriptionUrl = when {
            appFeedUrl.isNotBlank() && appActive -> appFeedUrl
            license != null -> ShieldConfig.licenseSubscriptionUrl(license.token, operatorPlmn).takeIf { it.isNotBlank() }.orEmpty()
            appFeedUrl.isNotBlank() -> appFeedUrl
            else -> ""
        }
        if (subscriptionUrl.isBlank()) error("Нужен вход или активная ссылка подписки")

        val stored = MmkvManager.decodeSubscription(ShieldConfig.SUBSCRIPTION_ID)
        val created = stored == null
        val urlChanged = stored?.url != subscriptionUrl
        val uaChanged = stored?.userAgent != AppConfig.SUBSCRIPTION_USER_AGENT
        if (created || urlChanged || uaChanged) {
            MmkvManager.encodeSubscription(
                ShieldConfig.SUBSCRIPTION_ID,
                (stored ?: SubscriptionItem()).apply {
                    remarks = ShieldConfig.SUBSCRIPTION_TITLE
                    url = subscriptionUrl
                    // The panel whitelists our client by User-Agent (INCY / TaskoVPN).
                    userAgent = AppConfig.SUBSCRIPTION_USER_AGENT
                    enabled = true
                    autoUpdate = true
                    updateInterval = ShieldConfig.SUBSCRIPTION_UPDATE_INTERVAL_MINUTES
                },
            )
        }

        val cache = MmkvManager.decodeSubscriptions()
            .firstOrNull { it.guid == ShieldConfig.SUBSCRIPTION_ID }
            ?: error("Подписка TASKO VPN не создана")

        val imported = MmkvManager.decodeServerList(ShieldConfig.SUBSCRIPTION_ID)
        val ageMs = System.currentTimeMillis() - cache.subscription.lastUpdated
        val stale = cache.subscription.lastUpdated <= 0L ||
            ageMs >= TimeUnit.MINUTES.toMillis(ShieldConfig.SUBSCRIPTION_MAX_AGE_MINUTES)

        if (forceRefresh || created || urlChanged || imported.isEmpty() || stale) {
            val result = AngConfigManager.updateConfigViaSub(cache)
            LogUtil.i(
                TAG,
                "subscription sync: configs=${result.configCount} ok=${result.successCount} " +
                    "fail=${result.failureCount}",
            )
            var failed = isSubscriptionRefreshFailure(result, imported.isNotEmpty(), failOnRefreshError)
            if (failed) {
                // Multi-mirror cascade (RF): jsDelivr -> GitHub Raw -> Telegram web preview -> Pages/Workers.
                val altUrls = license?.let { ShieldConfig.licenseSubscriptionFallbackUrls(it.token, operatorPlmn, subscriptionUrl) }.orEmpty()
                for (altUrl in altUrls) {
                    val ok = runCatching {
                        if (isTelegramWebPreviewUrl(altUrl)) {
                            val html = fetchText(altUrl, accept = "text/html,text/plain,*/*") ?: return@runCatching false
                            val links = extractLinksFromTelegramHtml(html)
                            if (links.isEmpty()) return@runCatching false
                            val payload = links.joinToString("\n")
                            val (count, _) = AngConfigManager.importBatchConfig(payload, ShieldConfig.SUBSCRIPTION_ID, append = false)
                            LogUtil.i(TAG, "subscription fallback via Telegram preview: imported=$count")
                            count > 0
                        } else {
                            val altSub = (MmkvManager.decodeSubscription(ShieldConfig.SUBSCRIPTION_ID) ?: cache.subscription).apply { url = altUrl }
                            MmkvManager.encodeSubscription(ShieldConfig.SUBSCRIPTION_ID, altSub)
                            val altCache = MmkvManager.decodeSubscriptions().firstOrNull { it.guid == ShieldConfig.SUBSCRIPTION_ID } ?: return@runCatching false
                            val altResult = AngConfigManager.updateConfigViaSub(altCache)
                            LogUtil.i(TAG, "subscription fallback sync via $altUrl: ok=${altResult.successCount} fail=${altResult.failureCount}")
                            !isSubscriptionRefreshFailure(altResult, imported.isNotEmpty(), failOnRefreshError)
                        }
                    }.onFailure { LogUtil.w(TAG, "subscription fallback failed: $altUrl ${it.message}") }.getOrDefault(false)
                    if (ok) {
                        failed = false
                        break
                    }
                }
                // Restore canonical URL for future refreshes.
                runCatching {
                    val restore = (MmkvManager.decodeSubscription(ShieldConfig.SUBSCRIPTION_ID) ?: cache.subscription).apply { url = subscriptionUrl }
                    MmkvManager.encodeSubscription(ShieldConfig.SUBSCRIPTION_ID, restore)
                }
            }
            if (failed) {
                val backupImported = runCatching { tryImportBackupNodes(cache.guid) }.getOrDefault(0)
                if (backupImported > 0) {
                    LogUtil.w(TAG, "subscription sync failed, imported $backupImported backup nodes")
                } else if (failOnRefreshError) {
                    error("Не удалось обновить подписку. Проверьте интернет и ссылку активации.")
                }
            }
        }

        // Keep the periodic updater in sync with the subscription we just (re)created.
        runCatching { SubscriptionUpdater.syncOne(subId = ShieldConfig.SUBSCRIPTION_ID) }
            .onFailure { LogUtil.e(TAG, "failed to schedule subscription update", it) }

        // Единый лимит скорости, измеренный по всем серверам подписки.
        val speedLimited = ShieldSpeedPolicy.applyToSubscription()
        if (speedLimited > 0) {
            LogUtil.i(TAG, "speed policy applied to $speedLimited server profiles")
        }

        ShieldPrefs.setBootstrapped(true)
        return MmkvManager.decodeServerList(ShieldConfig.SUBSCRIPTION_ID).size
    }

    /**
     * Forces a re-download for the licensed device.
     *
     * Unlike [ensureSubscription] this fails when the panel refuses the request
     * or returns an empty list, so the settings screen cannot report a stale
     * server count as a successful update.
     */
    fun refreshSubscription(): Int {
        runCatching { refreshRuRelayLinks() }
        return ensureSubscription(forceRefresh = true, failOnRefreshError = true)
    }

    internal fun refreshRuRelayLinks() {
        val preferred = runCatching { raceMirrorBase(2_500L) }.getOrNull()
        val mirrors = mutableListOf<String>()
        if (!preferred.isNullOrBlank()) {
            val p = preferred.trimEnd('/')
            mirrors.add("$p/generated/free_snapshot.json")
            mirrors.add("$p/shared/active_mirrors.json") // harmless probe fallback if needed
        }
        mirrors.addAll(ShieldConfig.SNAPSHOT_MIRRORS)
        for (url in mirrors.distinct()) {
            try {
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 2_500
                    readTimeout = 3_500
                    instanceFollowRedirects = true
                    requestMethod = "GET"
                    setRequestProperty("Accept", "application/json,text/plain,*/*")
                }
                val code = conn.responseCode
                val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                val text = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
                conn.disconnect()
                if (code !in 200..299 || text.isBlank()) continue
                val links = extractJsonStringArray(text, "ru_relay_links")
                    .filter { isSupportedBackupLink(it) }
                    .distinct()
                    .take(10)
                if (links.isNotEmpty()) {
                    ShieldPrefs.setRuRelayLinks(links)
                    LogUtil.i(TAG, "ru relay links refreshed from snapshot count=${links.size}")
                    return
                }
            } catch (t: Throwable) {
                LogUtil.w(TAG, "ru relay snapshot fetch failed: ${t.javaClass.simpleName}")
            }
        }
    }

    internal fun backupNodeCandidates(): List<String> =
        ShieldConfig.BACKUP_NODES_MIRRORS
            .map { it.trim() }
            .filter { it.isNotBlank() }
            .distinct()

    /**
     * Device-specific mirror order. jsDelivr is preferred; raw GitHub fallback remains.
     */
    internal fun backupNodeCandidates(@Suppress("UNUSED_PARAMETER") deviceId: String): List<String> =
        ShieldBackupNodes.select(ShieldConfig.BACKUP_NODES_MIRRORS, deviceId)

    internal fun parseBackupNodeLinks(text: String): List<String> =
        text.lineSequence()
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .filter { !it.startsWith("#") }
            .filter { isSupportedBackupLink(it) }
            .toList()

    internal fun isSupportedBackupLink(line: String): Boolean {
        val lower = line.lowercase()
        return lower.startsWith("vless://") ||
            lower.startsWith("vmess://") ||
            lower.startsWith("trojan://") ||
            lower.startsWith("ss://") ||
            lower.startsWith("hysteria2://") ||
            lower.startsWith("hy2://") ||
            lower.startsWith("wireguard://") ||
            lower.startsWith("wg://")
    }

    internal fun decodeBootstrapBundle(body: String): List<String> {
        val payloadB64 = extractJsonString(body, "payload")
        if (payloadB64.isBlank()) return emptyList()
        val obfuscated = try {
            java.util.Base64.getDecoder().decode(payloadB64)
        } catch (_: Throwable) {
            android.util.Base64.decode(payloadB64, android.util.Base64.DEFAULT)
        }
        val key = "TASKO-BUNDLE-2026".toByteArray(Charsets.UTF_8)
        val raw = ByteArray(obfuscated.size) { i -> (obfuscated[i].toInt() xor key[i % key.size].toInt()).toByte() }
        val checksum = extractJsonString(body, "checksum")
        if (checksum.isNotBlank()) {
            val digest = java.security.MessageDigest.getInstance("SHA-256").digest(raw)
            val hex = digest.joinToString("") { "%02x".format(it) }
            if (!hex.equals(checksum, ignoreCase = true)) {
                LogUtil.w(TAG, "bootstrap bundle checksum mismatch")
                return emptyList()
            }
        }
        val decoded = String(raw, Charsets.UTF_8)
        runCatching { persistRuRelayLinksFromJson(decoded) }
        val links = extractJsonStringArray(decoded, "links")
            .ifEmpty { extractJsonStringArray(decoded, "incy") }
        return links.filter { isSupportedBackupLink(it) }.distinct()
    }

    internal fun persistRuRelayLinksFromJson(json: String) {
        val links = extractJsonStringArray(json, "ru_relay_links")
            .filter { it.startsWith("vless://") || it.startsWith("trojan://") || it.startsWith("ss://") }
            .distinct()
            .take(10)
        if (links.isNotEmpty()) {
            ShieldPrefs.setRuRelayLinks(links)
            LogUtil.i(TAG, "ru relay links updated count=${links.size}")
        }
    }

    private fun extractJsonString(json: String, key: String): String {
        val regex = Regex("\"" + Regex.escape(key) + "\"\\s*:\\s*\"([^\"]*)\"")
        return regex.find(json)?.groupValues?.getOrNull(1).orEmpty()
    }

    private fun extractJsonStringArray(json: String, key: String): List<String> {
        val arrayRegex = Regex("\"" + Regex.escape(key) + "\"\\s*:\\s*\\[(.*?)]", RegexOption.DOT_MATCHES_ALL)
        val inner = arrayRegex.find(json)?.groupValues?.getOrNull(1) ?: return emptyList()
        if (inner.isBlank()) return emptyList()
        val itemRegex = Regex("\"((?:\\\\.|[^\"])*)\"")
        return itemRegex.findAll(inner).map { it.groupValues[1].replace("\\\"", "\"").replace("\\\\", "\\") }.toList()
    }

    // ---------------------------------------------------------------- DPI presets remote refresh (no APK rebuild)

    internal fun refreshDpiPresets() {
        val localVersion = ShieldPrefs.dpiPresetsVersion()
        val preferred = runCatching { raceMirrorBase(2_500L) }.getOrNull()
        val mirrors = mutableListOf<String>()
        if (!preferred.isNullOrBlank()) {
            val p = preferred.trimEnd('/')
            mirrors.add("$p/shared/dpi_presets.json")
            mirrors.add("$p/generated/free_snapshot.json")
        }
        mirrors.addAll(ShieldConfig.DPI_PRESETS_MIRRORS)
        for (url in mirrors.distinct()) {
            try {
                val text = fetchText(url, accept = "application/json,text/plain,*/*") ?: continue
                val candidate = if (isTelegramWebPreviewUrl(url)) extractDpiPresetsJsonFromTelegramHtml(text) else text.trim()
                if (candidate.isNullOrBlank()) continue
                val parsed = ShieldMasking.parsePresetsJson(candidate)
                if (parsed.isEmpty()) continue
                val remoteVersion = runCatching { JSONObject(candidate).optInt("version", 0) }.getOrDefault(0)
                if (remoteVersion > localVersion || ShieldPrefs.dpiPresetsJson().isNullOrBlank()) {
                    ShieldPrefs.setDpiPresetsJson(candidate)
                    ShieldPrefs.setDpiPresetsVersion(remoteVersion)
                    LogUtil.i(TAG, "dpi presets updated from mirror version=$remoteVersion count=${parsed.size}")
                } else {
                    LogUtil.i(TAG, "dpi presets up-to-date version=$localVersion")
                }
                return
            } catch (t: Throwable) {
                LogUtil.w(TAG, "dpi presets mirror failed: ${t.javaClass.simpleName}")
            }
        }
    }

    internal fun isTelegramWebPreviewUrl(url: String): Boolean =
        url.startsWith("https://t.me/s/", ignoreCase = true) || url.startsWith("http://t.me/s/", ignoreCase = true)

    private fun fetchText(url: String, accept: String = "text/plain,*/*", timeoutMs: Int = 3_500): String? {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 2_500
            readTimeout = timeoutMs
            instanceFollowRedirects = true
            requestMethod = "GET"
            setRequestProperty("Accept", accept)
            setRequestProperty("User-Agent", AppConfig.SUBSCRIPTION_USER_AGENT)
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
        conn.disconnect()
        if (code !in 200..299 || text.isBlank()) return null
        return text
    }

    /**
     * Fast parallel mirror ping-race (Promise.any equivalent) over active_mirrors.json.
     * Timeout 2.5s per candidate; returns first healthy mirror base URL.
     */
    internal fun raceMirrorBase(timeoutMs: Long = 2_500L): String? {
        val candidates = linkedSetOf<String>()
        // Known manifest locations (static, RF-friendly first)
        val manifestUrls = listOf(
            "https://tasko.alwaysdata.net/shared/active_mirrors.json",
            "https://murshahsinov-bit.github.io/vpn-constructor/shared/active_mirrors.json",
            "https://murshahsinov-bit.github.io/taskovpn-mirror/shared/active_mirrors.json",
            "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/shared/active_mirrors.json"
        )
        for (manifestUrl in manifestUrls) {
            try {
                val text = fetchText(manifestUrl, accept = "application/json,text/plain,*/*", timeoutMs = timeoutMs.toInt()) ?: continue
                val active = extractJsonString(text, "active").trim().trimEnd('/')
                if (active.startsWith("http")) candidates.add(active)
                val urls = extractJsonStringArray(text, "url")
                    .map { it.trim().trimEnd('/') }
                    .filter { it.startsWith("http") }
                // also parse "mirrors":[{"url":...}] manually by scanning objects
                val objUrlRegex = Regex("\"url\"\\s*:\\s*\"(https?://[^\"]+)\"")
                objUrlRegex.findAll(text).forEach { m ->
                    val u = m.groupValues[1].trim().trimEnd('/')
                    if (u.isNotBlank()) candidates.add(u)
                }
                if (candidates.isNotEmpty()) break
            } catch (_: Throwable) {
            }
        }
        // Fallback candidates if manifest unavailable
        if (candidates.isEmpty()) {
            candidates.addAll(listOf(
                "https://tasko.alwaysdata.net",
                "https://murshahsinov-bit.github.io/vpn-constructor",
                "https://murshahsinov-bit.github.io/taskovpn-mirror",
                "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main"
            ))
        }

        val pool = Executors.newFixedThreadPool(candidates.size.coerceAtMost(6))
        try {
            val futures = candidates.map { base ->
                pool.submit(Callable {
                    val probe = when {
                        base.contains("cdn.jsdelivr.net") || base.contains("github.io") -> "$base/shared/active_mirrors.json"
                        else -> "$base/health"
                    }
                    val conn = (URL(probe).openConnection() as HttpURLConnection).apply {
                        connectTimeout = timeoutMs.toInt()
                        readTimeout = timeoutMs.toInt()
                        instanceFollowRedirects = true
                        requestMethod = "GET"
                        setRequestProperty("User-Agent", AppConfig.SUBSCRIPTION_USER_AGENT)
                    }
                    val code = try { conn.responseCode } finally { conn.disconnect() }
                    if (code in 200..399) base else throw IOException("bad_status_$code")
                })
            }
            val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeoutMs)
            // Poll for first completed success (Promise.any equivalent)
            while (System.nanoTime() < deadline) {
                var allDone = true
                for (f in futures) {
                    if (f.isDone) {
                        val ok = runCatching { f.get(0, TimeUnit.MILLISECONDS) }.getOrNull()
                        if (!ok.isNullOrBlank()) return ok
                    } else {
                        allDone = false
                    }
                }
                if (allDone) break
                Thread.sleep(50)
            }
            // Last chance: return any completed success
            for (f in futures) {
                if (f.isDone) {
                    val ok = runCatching { f.get() }.getOrNull()
                    if (!ok.isNullOrBlank()) return ok
                }
            }
            return null
        } finally {
            pool.shutdownNow()
        }
    }

    /**
     * Parse t.me/s/<channel> web preview HTML and extract latest post payload.
     * Supports:
     *  - raw vless/vmess/trojan/ss links
     *  - base64-encoded subscription payload (decodes to links)
     *  - JSON object (e.g. dpi_presets.json posted as text)
     */
    internal fun extractLinksFromTelegramHtml(html: String): List<String> {
        val texts = extractTelegramPostTexts(html)
        val links = mutableListOf<String>()
        for (text in texts.asReversed()) { // newest first
            links += extractLinksFromText(text)
            if (links.isNotEmpty()) break
        }
        return links.distinct()
    }

    internal fun extractDpiPresetsJsonFromTelegramHtml(html: String): String? {
        val texts = extractTelegramPostTexts(html)
        for (text in texts.asReversed()) {
            val trimmed = text.trim()
            val candidate = when {
                trimmed.startsWith("{") && trimmed.contains("\"presets\"") -> trimmed
                else -> decodeBase64ToString(trimmed)?.takeIf { it.trim().startsWith("{") && it.contains("\"presets\"") }
            }
            if (candidate != null && ShieldMasking.parsePresetsJson(candidate).isNotEmpty()) return candidate
        }
        return null
    }

    private fun extractTelegramPostTexts(html: String): List<String> {
        val blockRegex = Regex(
            """<div[^>]+class="[^"]*tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>""",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )
        return blockRegex.findAll(html).map { m ->
            var s = m.groupValues[1]
            s = s.replace(Regex("<br\\s*/?>", RegexOption.IGNORE_CASE), "\n")
            s = s.replace(Regex("</p>|</div>", RegexOption.IGNORE_CASE), "\n")
            s = s.replace(Regex("<[^>]+>"), "")
            s = decodeHtmlEntities(s)
            s.trim()
        }.filter { it.isNotBlank() }.toList()
    }

    private fun decodeHtmlEntities(text: String): String = text
        .replace("&amp;", "&")
        .replace("&quot;", "\"")
        .replace("&#39;", "'")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&nbsp;", " ")

    internal fun extractLinksFromText(text: String): List<String> {
        val out = mutableListOf<String>()
        val regex = Regex("""(?im)\b(?:vless|vmess|trojan|ss|hysteria2|hy2|wireguard|wg)://[^\s"'<>]+""")
        regex.findAll(text).forEach { out += it.value.trim() }

        if (out.isEmpty()) {
            // Try base64 payload (whole text or long token)
            val compact = text.trim().replace("\\s+".toRegex(), "")
            val decoded = decodeBase64ToString(compact)
            if (decoded != null) {
                regex.findAll(decoded).forEach { out += it.value.trim() }
                if (out.isEmpty()) {
                    decoded.lineSequence().map { it.trim() }.filter { isSupportedBackupLink(it) }.forEach { out += it }
                }
            }
        }
        return out.filter { isSupportedBackupLink(it) }.distinct()
    }

    private fun decodeBase64ToString(raw: String): String? = runCatching {
        val s = raw.trim().replace('-', '+').replace('_', '/')
        val pad = (4 - (s.length % 4)) % 4
        val padded = s + "=".repeat(pad)
        val bytes = try {
            java.util.Base64.getDecoder().decode(padded)
        } catch (_: Throwable) {
            android.util.Base64.decode(padded, android.util.Base64.DEFAULT)
        }
        String(bytes, Charsets.UTF_8)
    }.getOrNull()

    private fun tryImportBackupNodes(subId: String): Int {
        val links = fetchBackupNodes() ?: return 0
        if (links.isEmpty()) return 0
        val payload = links.joinToString("\n")
        val (count, _) = AngConfigManager.importBatchConfig(payload, subId, append = false)
        return count
    }

    private fun fetchBackupNodes(): List<String>? {
        val deviceId = runCatching { ShieldLicense.deviceId() }.getOrDefault("")
        for (url in backupNodeCandidates(deviceId)) {
            try {
                val accept = if (isTelegramWebPreviewUrl(url)) "text/html,text/plain,*/*" else "application/json,text/plain,*/*"
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 2_500
                    readTimeout = 3_500
                    instanceFollowRedirects = true
                    requestMethod = "GET"
                    setRequestProperty("Accept", accept)
                    setRequestProperty("User-Agent", AppConfig.SUBSCRIPTION_USER_AGENT)
                }
                val code = conn.responseCode
                val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                val text = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
                conn.disconnect()
                if (code !in 200..299 || text.isBlank()) {
                    LogUtil.w(TAG, "bootstrap bundle mirror returned HTTP $code")
                    continue
                }
                val links = runCatching {
                    val trimmed = text.trimStart()
                    when {
                        isTelegramWebPreviewUrl(url) -> extractLinksFromTelegramHtml(text)
                        ShieldBackupNodes.isBundleUrl(url) || (trimmed.startsWith("{") && trimmed.contains("\"payload\"")) -> decodeBootstrapBundle(text)
                        trimmed.startsWith("{") -> {
                            // Snapshot JSON (free_snapshot.json) or similar.
                            runCatching { persistRuRelayLinksFromJson(text) }
                            val direct = extractJsonStringArray(text, "links")
                                .ifEmpty { extractJsonStringArray(text, "incy") }
                            direct.filter { isSupportedBackupLink(it) }.distinct()
                        }
                        else -> parseBackupNodeLinks(text)
                    }
                }.getOrElse {
                    LogUtil.w(TAG, "bootstrap bundle decode failed: ${it.javaClass.simpleName}")
                    emptyList()
                }
                if (links.isNotEmpty()) {
                    LogUtil.i(TAG, "bootstrap nodes fetched from mirror: $url")
                    return links
                }
            } catch (t: Throwable) {
                LogUtil.w(TAG, "bootstrap bundle fetch failed: ${t.javaClass.simpleName}")
            }
        }
        return null
    }

    /**
     * Whether a subscription update round must surface an error.
     *
     * A background sync may keep the cached nodes when the panel is unreachable,
     * but a first-time setup and an explicit refresh have nothing to fall back
     * on. Reporting the cached size as "updated" hid a 403 from the user.
     */
    internal fun isSubscriptionRefreshFailure(
        result: SubscriptionUpdateResult,
        hasCachedProfiles: Boolean,
        strict: Boolean,
    ): Boolean {
        if (result.configCount > 0 && result.successCount > 0) return false
        return strict || !hasCachedProfiles
    }

    /** GUIDs belonging to the built-in subscription, falling back to everything stored. */
    fun serverGuids(): List<String> {
        val own = MmkvManager.decodeServerList(ShieldConfig.SUBSCRIPTION_ID)
        return if (own.isNotEmpty()) own else MmkvManager.decodeAllServerList()
    }

    /** Profiles ready to be rendered by the UI. */
    fun servers(): List<ShieldServer> = serverGuids().mapNotNull { guid ->
        val profile = MmkvManager.decodeServerConfig(guid) ?: return@mapNotNull null
        val rawTitle = profile.remarks.ifBlank { "Сервер" }
        val title = cleanServerName(rawTitle)
        ShieldServer(
            guid = guid,
            title = title,
            subtitle = describe(profile),
            flag = firstFlag(rawTitle) ?: "🌐",
            country = countryOf(title),
            address = profile.server.orEmpty(),
            port = profile.serverPort.orEmpty(),
            sni = profile.sni.orEmpty(),
        )
    }

    /** "🇩🇪 Германия · XHTTP 2" → "Германия"; plain "Берлин" stays as is. */
    internal fun countryOf(title: String): String {
        val head = cleanServerName(title).substringBefore(" · ").trim()
        val flag = firstFlag(head) ?: return head
        return head.replace(flag, "").trim().ifBlank { head }
    }

    /**
     * Drops decoration that subscription authors put into remarks: flags and
     * separators, marketing blocks ("🔥Join+Telegram:…") and trailing tags like
     * "| [BL]". The result is a plain country/city name for the picker.
     */
    internal fun cleanServerName(text: String): String {
        var result = stripLeadingDecorations(text)
        result = result.replace(
            Regex("""(?i).*join\+\s*telegram:\S*\s*"""),
            "",
        )
        result = stripLeadingDecorations(result)
        result = result.replace(Regex("""\|?\s*\[[^\]]{1,16}\]\s*$"""), "")
        result = result.replace(Regex("""(?i)\s*[|·]?\s*v2cross(?:\.com)?\s*$"""), "")
        // An IP is connection metadata, not a country/city name. It belongs in
        // the long-press details only, never in the picker or the home card.
        result = IPV4.replace(result, "")
        result = IPV6.replace(result, "")
        result = normalizeSeparators(result)
        result = result.replace(
            Regex(
                """\s*·\s*(XHTTP|TCP|VLESS|WS|GRPC|H2|HTTP|QUIC|KCP)\b\s*\d*\s*$""",
                RegexOption.IGNORE_CASE,
            ),
            "",
        )
        result = result.replace(Regex("""(?i)\s*[|·]?\s*v2cross(?:\.com)?\s*$"""), "")
        val normalized = normalizeSeparators(result).ifBlank { "Сервер" }
        return NAME_ALIASES[normalized] ?: normalized
    }

    /** Subscription authors sometimes label nodes with Chinese country names. */
    private val NAME_ALIASES = mapOf(
        "美国" to "США",
        "爱沙尼亚" to "Эстония",
        "德国" to "Германия",
        "英国" to "Великобритания",
        "法国" to "Франция",
        "日本" to "Япония",
        "韩国" to "Южная Корея",
        "荷兰" to "Нидерланды",
        "加拿大" to "Канада",
        "新加坡" to "Сингапур",
        "瑞士" to "Швейцария",
        "波兰" to "Польша",
        "瑞典" to "Швеция",
        "西班牙" to "Испания",
        "意大利" to "Италия",
        "土耳其" to "Турция",
        "巴西" to "Бразилия",
        "印度" to "Индия",
        "乌克兰" to "Украина",
        "俄罗斯" to "Россия",
        "香港" to "Гонконг",
        "台湾" to "Тайвань",
    )

    private val IPV4 = Regex("""\b(?:\d{1,3}\.){3}\d{1,3}\b""")
    private val IPV6 = Regex("""\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}\b""")

    private fun normalizeSeparators(value: String): String =
        Regex("""(?:\s*·\s*)+""").replace(value, " · ")
            .trimStart { it.isWhitespace() || (!it.isLetterOrDigit() && it.code > 0x2000) }
            .trim()
            .trim('|', '·', '-', ' ', '\u00a0')
            .trim()

    /**
     * Auto mode must not dial Russia: its nodes usually answer fastest, so the
     * race would always land there, while the user wants a foreign exit.
     */
    internal fun isRussian(server: ShieldServer): Boolean {
        val name = server.country.trim().lowercase()
        return server.flag == "🇷🇺" ||
            name == "россия" ||
            name == "рф" ||
            name == "russia" ||
            name == "russian federation" ||
            name == "москва" ||
            name == "санкт-петербург" ||
            name == "петербург"
    }

    private const val QUARANTINE_PREF = "shield_auto_quarantine_v1"

    private fun quarantineMap(): MutableMap<String, Long> {
        val raw = MmkvManager.decodeSettingsString(QUARANTINE_PREF).orEmpty()
        if (raw.isBlank()) return mutableMapOf()
        return runCatching {
            val obj = JSONObject(raw)
            val now = System.currentTimeMillis()
            val out = mutableMapOf<String, Long>()
            obj.keys().forEach { key ->
                val until = obj.optLong(key, 0L)
                if (until > now) out[key] = until
            }
            out
        }.getOrDefault(mutableMapOf())
    }

    private fun saveQuarantineMap(map: Map<String, Long>) {
        val now = System.currentTimeMillis()
        val obj = JSONObject()
        map.forEach { (k, v) -> if (v > now) obj.put(k, v) }
        MmkvManager.encodeSettings(QUARANTINE_PREF, obj.toString())
    }

    fun quarantineServer(guid: String, durationMs: Long = ShieldConfig.AUTO_QUARANTINE_MS) {
        if (guid.isBlank() || durationMs <= 0L) return
        val map = quarantineMap()
        val until = System.currentTimeMillis() + durationMs
        map[guid] = maxOf(map[guid] ?: 0L, until)
        saveQuarantineMap(map)
    }

    fun clearQuarantine(guid: String) {
        if (guid.isBlank()) return
        val map = quarantineMap()
        if (map.remove(guid) != null) saveQuarantineMap(map)
    }

    fun isQuarantined(guid: String, now: Long = System.currentTimeMillis()): Boolean {
        if (guid.isBlank()) return false
        val raw = MmkvManager.decodeSettingsString(QUARANTINE_PREF).orEmpty()
        if (raw.isBlank()) return false
        val until = runCatching { JSONObject(raw).optLong(guid, 0L) }.getOrDefault(0L)
        if (until <= now) {
            if (until > 0L) {
                val map = quarantineMap()
                if (map.remove(guid) != null) saveQuarantineMap(map)
            }
            return false
        }
        return true
    }

    /**
     * Country rows for the picker: one row per country with its fastest reachable
     * node. Countries whose nodes all failed the probe are hidden, so a dead list
     * never looks selectable. Falls back to the raw list while nothing is probed.
     */
    internal fun groupCountries(
        servers: List<ShieldServer>,
        pings: Map<String, Long>,
        hideUnreachable: Boolean = true,
    ): List<ShieldCountry> = servers
        .groupBy { "${it.flag}|${it.country}" }
        .mapNotNull { (key, group) ->
            val probed = group.mapNotNull { server ->
                pings[server.guid]?.let { ping -> server to ping }
            }
            val reachable = probed
                .filter { it.second != Long.MAX_VALUE }
                .minByOrNull { it.second }
            val anyUnknown = group.any { pings[it.guid] == null }
            if (reachable == null && hideUnreachable && !anyUnknown) return@mapNotNull null
            val best = reachable ?: probed.minByOrNull { it.second } ?: (group.first() to Long.MAX_VALUE)
            ShieldCountry(
                key = key,
                flag = best.first.flag,
                name = best.first.country.ifBlank { best.first.title },
                serverCount = group.size,
                bestGuid = best.first.guid,
                bestPingMs = best.second,
            )
        }
        .sortedBy { it.bestPingMs }

    /**
     * Country rows plus their nodes, keyed by [ShieldCountry.key]. Computed by the
     * controller off the main thread so a composable never touches the repository.
     */
    internal fun countryGroups(
        servers: List<ShieldServer>,
        pings: Map<String, Long>,
        hideUnreachable: Boolean = true,
    ): Pair<List<ShieldCountry>, Map<String, List<ShieldServer>>> {
        val countries = groupCountries(servers, pings, hideUnreachable)
        return countries to countries.associate { it.key to serversInCountry(servers, pings, it) }
    }

    /**
     * Every node of one country, fastest first — the drill-down behind a country
     * row. Unprobed nodes go last instead of disappearing: the user asked for the
     * whole country, not just the nodes that already answered.
     */
    internal fun serversInCountry(
        servers: List<ShieldServer>,
        pings: Map<String, Long>,
        country: ShieldCountry,
    ): List<ShieldServer> = servers
        .filter { server ->
            server.flag == country.flag &&
                server.country.ifBlank { server.title } == country.name
        }
        .sortedWith(
            compareBy(
                { pings[it.guid] ?: Long.MAX_VALUE },
                { it.title },
            ),
        )

    /**
     * Country flag of a remark as an emoji string, or null when it has none.
     *
     * Implemented by scanning code points instead of a regex: the flag is a pair of
     * regional indicators in the supplementary plane, and Android's ICU regex engine
     * does not reliably match lone surrogate escapes such as `\uD83C`.
     */
    private fun firstFlag(text: String): String? {
        val codePoints = text.codePoints().toArray()
        for (index in 0 until codePoints.size - 1) {
            val first = codePoints[index]
            val second = codePoints[index + 1]
            if (first in REGIONAL_FIRST..REGIONAL_LAST && second in REGIONAL_FIRST..REGIONAL_LAST) {
                return String(Character.toChars(first)) + String(Character.toChars(second))
            }
        }
        return null
    }

    /**
     * Removes the decorative prefix that subscription authors put in front of the
     * name: country flags, the globe/white-flag emoji, and the separators between
     * them ("🇩🇪 | 🌐 | Berlin" becomes "Berlin"). Text without such a prefix is
     * returned unchanged, so plain remarks keep working.
     */
    private fun stripLeadingDecorations(text: String): String {
        var index = 0
        while (index < text.length) {
            val codePoint = text.codePointAt(index)
            val decoration = codePoint in REGIONAL_FIRST..REGIONAL_LAST ||
                codePoint == GLOBE ||
                codePoint == WHITE_FLAG ||
                codePoint == VARIATION_SELECTOR
            if (decoration) {
                index += Character.charCount(codePoint)
                continue
            }
            val char = text[index]
            if (char.isWhitespace() || char in DECORATION_SEPARATORS) {
                index++
                continue
            }
            break
        }
        return text.substring(index)
    }

    private const val REGIONAL_FIRST = 0x1F1E6
    private const val REGIONAL_LAST = 0x1F1FF
    private const val GLOBE = 0x1F310
    private const val WHITE_FLAG = 0x1F3F3
    private const val VARIATION_SELECTOR = 0xFE0F
    private const val DECORATION_SEPARATORS = "|•·/-:"


    fun profile(guid: String): ProfileItem? = MmkvManager.decodeServerConfig(guid)

    fun selectedGuid(): String? = MmkvManager.getSelectServer()

    /** Selects the first server when nothing valid is selected yet. */
    fun ensureServerSelected(): String? {
        val guids = serverGuids()
        if (guids.isEmpty()) return null
        val current = selectedGuid()
        if (current != null && guids.contains(current)) return current
        val first = guids.first()
        MmkvManager.setSelectServer(first)
        return first
    }

    fun selectServer(guid: String) {
        MmkvManager.setSelectServer(guid)
    }

    fun selectedServer(): ShieldServer? {
        val guid = selectedGuid() ?: return null
        return servers().firstOrNull { it.guid == guid }
    }

    /** One entry of the first-launch latency race. */
    data class ServerLatency(val guid: String, val delayMs: Long)

    /**
     * Races a plain TCP connect to every server's address:port in parallel and
     * returns the GUIDs sorted by connect time.
     *
     * Unreachable servers get [Long.MAX_VALUE] and therefore sink to the end,
     * but stay in the list so the failover loop can still try them.
     */
    fun rankServersByLatency(
        limit: Int = ShieldConfig.LATENCY_PROBE_COUNT,
        parallelism: Int = ShieldConfig.LATENCY_PARALLELISM,
        timeoutMs: Int = ShieldConfig.LATENCY_PROBE_TIMEOUT_MS,
        excludeQuarantined: Boolean = false,
    ): List<ServerLatency> {
        val candidates = serverGuids().asSequence()
            .take(limit)
            .mapNotNull { guid ->
                MmkvManager.decodeServerConfig(guid)?.let { guid to it }
            }
            .toList()
        if (candidates.isEmpty()) return emptyList()

        val pool = Executors.newFixedThreadPool(
            minOf(candidates.size, parallelism.coerceAtLeast(1)),
        )
        return try {
            val futures = candidates.map { (guid, profile) ->
                pool.submit(Callable { ServerLatency(guid, measureReachability(profile, timeoutMs)) })
            }
            val now = System.currentTimeMillis()
            futures.mapNotNull { future ->
                runCatching {
                    future.get(timeoutMs + 1_500L, TimeUnit.MILLISECONDS)
                }.getOrNull()
            }.sortedWith(
                compareBy<ServerLatency> {
                    if (excludeQuarantined && isQuarantined(it.guid, now) && it.delayMs != Long.MAX_VALUE) 1 else 0
                }.thenBy { it.delayMs }
            )
        } finally {
            pool.shutdownNow()
        }
    }

    /** Picks and stores the fastest reachable server. Returns its GUID. */
    fun selectFastestServer(): String? {
        val ranked = rankServersByLatency()
        val best = ranked.firstOrNull { it.delayMs != Long.MAX_VALUE } ?: ranked.firstOrNull()
        if (best != null) selectServer(best.guid)
        return best?.guid
    }

    /**
     * Cheap reachability probe used before the daemon is started.
     *
     * For Reality/TLS nodes it performs a real TLS handshake with the node's SNI:
     * DPI-blocked endpoints accept the TCP connection and then hang, so a plain
     * connect check cannot tell them apart. Nodes without transport security fall
     * back to a TCP connect.
     */
    private fun measureReachability(profile: ProfileItem, timeoutMs: Int): Long {
        val host = profile.server?.trim().orEmpty()
        val port = profile.serverPort?.trim()?.toIntOrNull()
        if (host.isBlank() || port == null || port !in 1..65_535) {
            // Direct profiles ("Прямой доступ (RU + ИИ)") carry no proxy server at all.
            // Their latency is the plain reachability of the probe endpoint, not N/A.
            return measureTcp(ShieldConfig.HEALTH_HOST, ShieldConfig.HEALTH_PORT, timeoutMs)
        }

        val security = profile.security?.trim()?.lowercase().orEmpty()
        if (security != "reality" && security != "tls") {
            return measureTcp(host, port, timeoutMs)
        }
        val serverName = sequenceOf(profile.sni, profile.host, host)
            .mapNotNull { it?.trim()?.takeIf(String::isNotBlank) }
            .firstOrNull()
            ?: return measureTcp(host, port, timeoutMs)
        return try {
            measureTls(host, port, serverName, timeoutMs)
        } catch (e: IllegalArgumentException) {
            // SNI is not a valid hostname (IP literal or strange token): TLS probe
            // cannot help, fall back to a plain connect.
            measureTcp(host, port, timeoutMs)
        }
    }

    private fun measureTcp(host: String, port: Int, timeoutMs: Int): Long = try {
        val started = System.nanoTime()
        Socket().use { socket ->
            socket.tcpNoDelay = true
            socket.connect(InetSocketAddress(host, port), timeoutMs)
        }
        (System.nanoTime() - started) / 1_000_000L
    } catch (e: Exception) {
        LogUtil.d(TAG, "latency probe $host:$port failed: ${e.message}")
        Long.MAX_VALUE
    }

    /**
     * TLS ClientHello against the node with its own SNI.
     *
     * Reality serves the impersonated site's certificate, so the handshake only
     * completes when the connection actually reaches the node. Certificate
     * validation is intentionally disabled: the probe measures reachability, not
     * trust (the node's identity is verified by Xray's Reality key later).
     */
    private fun measureTls(host: String, port: Int, serverName: String, timeoutMs: Int): Long {
        val sni = SNIHostName(serverName)
        val started = System.nanoTime()
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(TRUST_ALL), SecureRandom())
        Socket().use { plain ->
            plain.tcpNoDelay = true
            plain.connect(InetSocketAddress(host, port), timeoutMs)
            plain.soTimeout = timeoutMs
            context.socketFactory.createSocket(plain, serverName, port, true).use { socket ->
                val tls = socket as SSLSocket
                tls.sslParameters = tls.sslParameters.apply { serverNames = listOf(sni) }
                tls.startHandshake()
            }
        }
        return (System.nanoTime() - started) / 1_000_000L
    }

    private val TRUST_ALL = object : X509TrustManager {
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) = Unit
        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) = Unit
        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }

    /**
     * End-to-end liveness check.
     *
     * Opens a SOCKS5 CONNECT through the local Xray inbound to [ShieldConfig.HEALTH_HOST].
     * A successful CONNECT means the VLESS/Reality/XHTTP handshake with the remote server
     * worked and the outbound really carries traffic.
     */
    fun probeSocks(socksPort: Int, timeoutMs: Int = ShieldConfig.PROBE_TIMEOUT_MS): Boolean {
        if (socksPort <= 0) return false
        return try {
            Socket().use { socket ->
                // 127.0.0.1, not "localhost"/loopback family: the Xray SOCKS inbound listens on IPv4 loopback.
                socket.connect(InetSocketAddress(InetAddress.getByName(LOOPBACK_HOST), socksPort), timeoutMs)
                socket.soTimeout = timeoutMs
                val output = socket.getOutputStream()
                val input = socket.getInputStream()

                // Greeting: SOCKS5, one method, "no auth".
                output.write(byteArrayOf(0x05, 0x01, 0x00))
                output.flush()
                val greeting = ByteArray(2)
                if (!readFully(input, greeting)) return false
                if (greeting[0] != 0x05.toByte() || greeting[1] != 0x00.toByte()) return false

                // CONNECT to the probe host using a domain-name address.
                val host = ShieldConfig.HEALTH_HOST.toByteArray(Charsets.US_ASCII)
                val request = byteArrayOf(0x05, 0x01, 0x00, 0x03, host.size.toByte()) + host +
                    byteArrayOf(
                        (ShieldConfig.HEALTH_PORT shr 8).toByte(),
                        (ShieldConfig.HEALTH_PORT and 0xFF).toByte(),
                    )
                output.write(request)
                output.flush()

                val head = ByteArray(4)
                if (!readFully(input, head)) return false
                if (head[0] != 0x05.toByte() || head[1] != 0x00.toByte()) return false

                // Consume BND.ADDR / BND.PORT so the socket is in a clean state.
                val consumed = when (head[3].toInt()) {
                    0x01 -> readFully(input, ByteArray(4)) && readFully(input, ByteArray(2))
                    0x03 -> {
                        val length = ByteArray(1)
                        readFully(input, length) &&
                            readFully(input, ByteArray(length[0].toInt() and 0xFF)) &&
                            readFully(input, ByteArray(2))
                    }
                    0x04 -> readFully(input, ByteArray(16)) && readFully(input, ByteArray(2))
                    else -> false
                }
                if (!consumed) return false

                // A CONNECT alone does not prove the tunnel carries traffic: dead
                // nodes accept it and then drop the payload. Request a tiny page
                // through the tunnel and require a real HTTP response.
                val httpRequest = (
                    "GET ${ShieldConfig.HEALTH_PATH} HTTP/1.1\r\n" +
                        "Host: ${ShieldConfig.HEALTH_HOST}\r\n" +
                        "User-Agent: ShieldVPN\r\n" +
                        "Connection: close\r\n\r\n"
                    ).toByteArray(Charsets.US_ASCII)
                output.write(httpRequest)
                output.flush()

                val response = ByteArray(5)
                readFully(input, response) &&
                    response.contentEquals("HTTP/".toByteArray(Charsets.US_ASCII))
            }
        } catch (e: Exception) {
            LogUtil.d(TAG, "probe failed on port $socksPort: ${e.message}")
            false
        }
    }

    /**
     * Measures the real round-trip time of the running tunnel.
     *
     * The core's own delay test gives up (`-1`) on endpoints it cannot speak to, which the UI
     * renders as `N/A`. This measures a plain HTTP request through the local SOCKS inbound
     * instead, so a working tunnel always has a number to show.
     *
     * @return milliseconds, or -1 when the tunnel does not carry traffic.
     */
    fun measureSocksDelay(socksPort: Int, timeoutMs: Int = ShieldConfig.PROBE_TIMEOUT_MS): Long {
        if (socksPort <= 0) return -1L
        return try {
            Socket().use { socket ->
                socket.connect(InetSocketAddress(InetAddress.getByName(LOOPBACK_HOST), socksPort), timeoutMs)
                socket.soTimeout = timeoutMs
                socket.tcpNoDelay = true
                val output = socket.getOutputStream()
                val input = socket.getInputStream()

                output.write(byteArrayOf(0x05, 0x01, 0x00))
                output.flush()
                val greeting = ByteArray(2)
                if (!readFully(input, greeting)) return -1L
                if (greeting[0] != 0x05.toByte() || greeting[1] != 0x00.toByte()) return -1L

                val host = ShieldConfig.HEALTH_HOST.toByteArray(Charsets.US_ASCII)
                val request = byteArrayOf(0x05, 0x01, 0x00, 0x03, host.size.toByte()) + host +
                    byteArrayOf(
                        (ShieldConfig.HEALTH_PORT shr 8).toByte(),
                        (ShieldConfig.HEALTH_PORT and 0xFF).toByte(),
                    )
                val startedAt = System.nanoTime()
                output.write(request)
                output.flush()

                val head = ByteArray(4)
                if (!readFully(input, head)) return -1L
                if (head[0] != 0x05.toByte() || head[1] != 0x00.toByte()) return -1L
                val consumed = when (head[3].toInt()) {
                    0x01 -> readFully(input, ByteArray(4)) && readFully(input, ByteArray(2))
                    0x03 -> {
                        val length = ByteArray(1)
                        readFully(input, length) &&
                            readFully(input, ByteArray(length[0].toInt() and 0xFF)) &&
                            readFully(input, ByteArray(2))
                    }
                    0x04 -> readFully(input, ByteArray(16)) && readFully(input, ByteArray(2))
                    else -> false
                }
                if (!consumed) return -1L

                val httpRequest = (
                    "GET ${ShieldConfig.HEALTH_PATH} HTTP/1.1\r\n" +
                        "Host: ${ShieldConfig.HEALTH_HOST}\r\n" +
                        "User-Agent: ShieldVPN\r\n" +
                        "Connection: close\r\n\r\n"
                    ).toByteArray(Charsets.US_ASCII)
                output.write(httpRequest)
                output.flush()

                val response = ByteArray(5)
                if (!readFully(input, response)) return -1L
                if (!response.contentEquals("HTTP/".toByteArray(Charsets.US_ASCII))) return -1L
                val elapsedMs = (System.nanoTime() - startedAt) / 1_000_000L
                if (elapsedMs <= 0L) 1L else elapsedMs
            }
        } catch (e: Exception) {
            LogUtil.d(TAG, "delay probe failed on port $socksPort: ${e.message}")
            -1L
        }
    }

    /** A neutral transport tag only: the picker must not leak IP, port or SNI. */    private fun describe(profile: ProfileItem): String {
        val transport = profile.network?.takeIf { it.isNotBlank() }?.uppercase()
        return transport ?: profile.configType.name
    }

    private fun readFully(input: InputStream, buffer: ByteArray): Boolean {
        var offset = 0
        while (offset < buffer.size) {
            val read = input.read(buffer, offset, buffer.size - offset)
            if (read < 0) return false
            offset += read
        }
        return true
    }
}
