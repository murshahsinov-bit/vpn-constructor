package com.v2ray.ang.shield

import com.v2ray.ang.BuildConfig
import java.net.URLEncoder

/**
 * Single source of truth for branded build configuration.
 *
 * The client uses signed licences (`SVS1…`) issued by the Cloudflare backend.
 * No account credentials are embedded in the app.
 */
object ShieldConfig {

    const val SUBSCRIPTION_HOST = "taskovpn-edge.tabasaranbusinessman.workers.dev"
    const val PAGES_HOST = "murshahsinov-bit.github.io"
    const val SITE_BASE_PATH = "/vpn-constructor/site"
    const val JSDELIVR_MIRROR_BASE = "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated"
    const val GITHUB_PAGES_MIRROR_BASE = "https://murshahsinov-bit.github.io/vpn-constructor/generated"
    const val JSDELIVR_STATIC_FALLBACK_BASE = "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main"
    const val GITHUB_PAGES_MIRROR2_BASE = "https://murshahsinov-bit.github.io/taskovpn-mirror"

    /**
     * Own RF-accessible API domain (Alwaysdata proxies /api/ and /sub/ to Cloudflare Worker).
     * Set to full URL like "https://tasko.alwaysdata.net" (or leave empty to disable).
     */
    const val CUSTOM_API_DOMAIN: String = "https://tasko.alwaysdata.net"

    /** Public endpoints used by the app. */
    val PANEL_FALLBACK_HOSTS = listOf(
        "tasko.alwaysdata.net",
        SUBSCRIPTION_HOST,
        PAGES_HOST,
    )

    /**
     * Panel root. A build made with `-PSHIELD_PANEL_URL=http://127.0.0.1:8098`
     * talks to a local worker instead (adb reverse + emulator/device tests).
     */
    private val panelBase: String =
        BuildConfig.PANEL_URL.trim().ifBlank { CUSTOM_API_DOMAIN.ifBlank { "https://$SUBSCRIPTION_HOST" } }

    /** Panel API root: licences, trial and pricing. */
    val PANEL_API_BASE_URL: String get() = panelBase

    /**
     * API mirror domains (ordered). Rotation starts from tasko.alwaysdata.net, then reserve custom domains.
     * Used for failover on transport/network errors (and GET-only on HTTP 5xx).
     */
    val API_MIRROR_DOMAINS: List<String> = listOf(
        "https://tasko.alwaysdata.net",
        "https://taskovpn-edge.tabasaranbusinessman.workers.dev",
        "https://taskonet.dpdns.org",
    )

    /**
     * API base cascade (RF-safe):
     * 1) API_MIRROR_DOMAINS (Alwaysdata first, then reserve custom domains)
     * 2) static fallback via cdn.jsdelivr.net (best-effort; only static assets)
     * 3) build override / pages as extra fallbacks
     */
    val PANEL_API_BASE_URLS: List<String> = buildList {
        API_MIRROR_DOMAINS.forEach { add(it.trim().removeSuffix("/")) }
        val custom = CUSTOM_API_DOMAIN.trim().removeSuffix("/")
        if (custom.isNotBlank()) add(custom)
        add(JSDELIVR_STATIC_FALLBACK_BASE)
        add("https://$PAGES_HOST")
        if (panelBase.isNotBlank()) add(panelBase)
    }.filter { it.isNotBlank() }.distinct()

    /** All panel domains for routing/failover checks. */
    val PANEL_DOMAINS: List<String> = PANEL_API_BASE_URLS.mapNotNull { url ->
        runCatching { java.net.URI(url).host?.lowercase() }.getOrNull()
    }.distinct()

    private val subscriptionBase: String get() = "$panelBase/sub"

    /** Android subscription list path (one share link per line). Legacy, kept for compatibility. */
    const val SUBSCRIPTION_PATH = "auto_happ.txt"

    /** iOS/TASKO INCY subscription list path. Legacy, kept for compatibility. */
    const val SUBSCRIPTION_IOS_PATH = "incy.txt"

    /** Fixed MMKV key so re-launches update the same subscription instead of adding new ones. */
    const val SUBSCRIPTION_ID = "shield_default_subscription"

    /**
     * Universal subscription URL (single link for TASKO VPN and INCY).
     * The token is the only credential; server auto-detects client by User-Agent/format.
     */
    fun licenseSubscriptionUrl(token: String, plmn: String? = null): String {
        val clean = token.trim()
        if (clean.isEmpty()) return ""
        val operator = ShieldOperatorDetector.normalizePlmn(plmn)
        val suffix = if (operator.isEmpty()) "" else "?operator=${URLEncoder.encode(operator, "UTF-8")}"
        return "$subscriptionBase/${URLEncoder.encode(clean, "UTF-8")}$suffix"
    }

    /**
     * Multi-mirror cascade for subscriptions/configs (RF-friendly order):
     * 1) jsDelivr CDN  2) GitHub Raw  3) Telegram channel web preview (t.me/s/...)  4) Pages/Workers reserve.
     * The Telegram URL is handled specially by the repository (HTML parsing), not as a plain subscription URL.
     */
    fun licenseSubscriptionFallbackUrls(token: String, plmn: String? = null, current: String = ""): List<String> {
        val clean = token.trim()
        if (clean.isEmpty()) return emptyList()
        val operator = ShieldOperatorDetector.normalizePlmn(plmn)
        val suffix = if (operator.isEmpty()) "" else "?operator=${URLEncoder.encode(operator, "UTF-8")}"
        val subId = try {
            val hex = java.security.MessageDigest.getInstance("SHA-256")
                .digest(clean.take(24).toByteArray(Charsets.UTF_8))
                .joinToString("") { "%02x".format(it) }
            hex.substring(0, 16)
        } catch (_: Throwable) {
            ""
        }
        val urls = mutableListOf<String>()
        // 1) jsDelivr CDN (static by subId + static incy)
        if (subId.isNotEmpty()) {
            urls.add("https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/$subId")
        }
        urls.add("https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/sub/incy.txt")
        // 1b) Independent GitHub Pages mirror repo (second domain reserve, no third-party domain registration)
        if (subId.isNotEmpty()) {
            urls.add("$GITHUB_PAGES_MIRROR2_BASE/sub/$subId")
        }
        urls.add("$GITHUB_PAGES_MIRROR2_BASE/sub/incy.txt")
        // 2) GitHub Raw
        if (subId.isNotEmpty()) {
            urls.add("https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/sub/$subId")
        }
        urls.add("https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/sub/incy.txt")
        // 3) Telegram channel web preview (parsed by ShieldRepository; cannot be blocked in RF without blocking Telegram)
        urls.add(TELEGRAM_RESERVE_CHANNEL_URL)
        // 4) Reserve domains: Pages / Workers / custom panel dynamic endpoints
        val bases = buildList {
            add("https://$PAGES_HOST")
            add("https://$SUBSCRIPTION_HOST")
            if (panelBase.isNotBlank()) add(panelBase)
        }.distinct()
        for (b in bases) {
            val base = b.trim().removeSuffix("/")
            if (base.isNotBlank()) urls.add("$base/sub/${URLEncoder.encode(clean, "UTF-8")}$suffix")
        }
        return urls.filter { it.isNotBlank() && it != current }.distinct()
    }

    /** Deep link the bot and the activation page hand back to the app. */
    const val ACTIVATION_SCHEME = "taskovpn"

    /** Legacy links continue to work after renaming. */
    const val LEGACY_ACTIVATION_SCHEME = "shieldvpn"
    const val ACTIVATION_HOST = "activate"

    const val SUBSCRIPTION_TITLE = "TASKO VPN"

    /** Refresh cached subscription when older than this. */
    const val SUBSCRIPTION_MAX_AGE_MINUTES = 15L

    /** Background subscription refresh interval. */
    const val SUBSCRIPTION_UPDATE_INTERVAL_MINUTES = 360L

    /** MMKV preference keys. */
    const val PREF_BOOTSTRAPPED = "shield_bootstrapped"
    const val PREF_AUTO_CONNECT = "shield_auto_connect"
    const val PREF_SERVER_RANKED = "shield_server_ranked"
    const val PREF_MEDIA_PROXY_DOMAINS_CUSTOM = "shield_media_proxy_custom_domains"
    const val PREF_OPERATOR_PLMN = "shield_operator_plmn"
    const val PREF_OPERATOR_OPT_IN = "shield_operator_opt_in"
    const val PREF_MASKING_MODE = "shield_masking_mode"

    /** Smart split: keep common RU apps outside VPN by package (addDisallowedApplication). */
    const val PREF_SMART_RU_BYPASS = "shield_smart_ru_bypass"

    /** App account auth (email OTP / Google). */
    const val PREF_APP_SESSION_TOKEN = "shield_app_session_token"
    const val PREF_APP_EMAIL = "shield_app_email"
    const val PREF_APP_USER_ID = "shield_app_user_id"
    const val PREF_APP_FEED_URL = "shield_app_feed_url"
    const val PREF_APP_PLAN = "shield_app_plan"
    const val PREF_APP_EXPIRES_AT = "shield_app_expires_at"

    /**
     * Domains routed through the VPN for stable media delivery.
     * Kept as technical routing rules; not exposed as user-facing marketing text.
     */
    val MEDIA_PROXY_DOMAINS = listOf(
        "domain:youtube.com",
        "domain:youtu.be",
        "domain:youtube-nocookie.com",
        "domain:googlevideo.com",
        "domain:ytimg.com",
        "domain:ggpht.com",
        "domain:youtubei.googleapis.com",
    )

    private val ROUTING_PREFIXES = listOf("domain:", "full:", "geosite:", "regexp:")

    /** Normalizes user-entered domain: strips scheme/path/wildcard and validates host. */
    fun normalizeCustomDomain(raw: String): String? {
        val value = raw.trim()
        if (ROUTING_PREFIXES.any { value.startsWith(it, ignoreCase = true) }) return value
        val host = value
            .removePrefix("https://")
            .removePrefix("http://")
            .substringBefore("/")
            .substringBefore("?")
            .removePrefix("*.")
            .trimEnd('.')
            .lowercase()
        if (host.length !in 3..253 || !host.contains('.')) return null
        if (!host.matches(Regex("[a-z0-9.-]+")) || host.startsWith('.') || host.contains("..")) return null
        return host
    }

    /** Converts user domain to Xray routing rule format (`domain:...`). */
    fun toRoutingDomain(raw: String): String {
        val value = normalizeCustomDomain(raw) ?: return ""
        return if (ROUTING_PREFIXES.any { value.startsWith(it, ignoreCase = true) }) value else "domain:$value"
    }

    /** All domains routed through VPN: built-in + user custom rules. */
    fun mediaProxyDomains(): List<String> =
        MEDIA_PROXY_DOMAINS + ShieldPrefs.mediaProxyDomainsCustom()
            .map(::toRoutingDomain)
            .filter { it.isNotEmpty() }

    // -------------------------------------------------------------- license

    const val PREF_LICENSE_TOKEN = "shield_license_token"
    const val PREF_LICENSE_EXPIRES_AT = "shield_license_expires_at"
    const val PREF_LICENSE_PLAN = "shield_license_plan"
    const val PREF_LICENSE_DEVICE = "shield_license_device"
    const val PREF_LICENSE_TRIAL = "shield_license_trial"
    const val PREF_LICENSE_DEVICE_ID = "shield_license_device_id"

    /** Support/bot entry point shown when trial is over or activation is needed. */
    const val BOT_URL = "https://t.me/taskovpnbot"

    /**
     * Data-plane probe endpoint, requested through the tunnel with a plain HTTP GET.
     */
    const val HEALTH_HOST = "connectivitycheck.gstatic.com"
    const val HEALTH_PORT = 80
    const val HEALTH_PATH = "/generate_204"

    const val CONNECT_TIMEOUT_MS = 12_000L
    const val PROBE_TIMEOUT_MS = 4_000
    const val PROBE_ATTEMPTS = 2
    const val PROBE_RETRY_DELAY_MS = 900L
    const val INTERNET_PROBE_TIMEOUT_MS = 4_000L
    const val INTERNET_PROBE_ATTEMPTS = 2
    const val INTERNET_PROBE_RETRY_DELAY_MS = 700L
    const val MAX_FAILOVER_SERVERS = 200
    const val STOP_GRACE_MS = 400L

    const val LATENCY_PROBE_COUNT = 1000
    const val LATENCY_PARALLELISM = 32
    // 3s was too tight for a Reality TLS handshake on RF mobile networks: the probe
    // timed out and the profile showed N/A even though the tunnel worked. 4.5s keeps the
    // worst case acceptable while removing false negatives.
    const val LATENCY_PROBE_TIMEOUT_MS = 4_500
    const val CONNECT_ROUNDS = 2

    // -------------------------------------------------------------- watchdog

    const val WATCHDOG_INTERVAL_MS = 45_000L
    const val WATCHDOG_PROBE_TIMEOUT_MS = 4_000L
    const val WATCHDOG_FAILURES_BEFORE_FAILOVER = 2
    const val AUTO_QUARANTINE_MS = 5 * 60_000L

    // -------------------------------------------------------------- bootstrap bundle (no open .txt mirrors)

    const val BOOTSTRAP_BUNDLE_URL =
        "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated/bundle.json"
    const val BOOTSTRAP_BUNDLE_FALLBACK_URL =
        "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/bundle.json"

    val BACKUP_NODES_MIRRORS: List<String> = listOf(
        // 1) jsDelivr CDN
        BOOTSTRAP_BUNDLE_URL,
        // 2) GitHub Raw
        BOOTSTRAP_BUNDLE_FALLBACK_URL,
        // 3) Telegram channel web preview (parsed as links/base64 from HTML)
        TELEGRAM_RESERVE_CHANNEL_URL,
        // 4) Reserve domains (Pages/Workers) - static generated snapshots/bundles if published
        "https://$PAGES_HOST/generated/bundle.json",
        "https://$SUBSCRIPTION_HOST/generated/bundle.json",
    )

    val SNAPSHOT_MIRRORS: List<String> = listOf(
        "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/generated/free_snapshot.json",
        "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/free_snapshot.json",
        TELEGRAM_RESERVE_CHANNEL_URL,
        "https://$PAGES_HOST/generated/free_snapshot.json",
        "https://$SUBSCRIPTION_HOST/generated/free_snapshot.json",
    )

    // -------------------------------------------------------------- remote DPI presets (no APK rebuild)

    const val PREF_DPI_PRESETS_VERSION = "shield_dpi_presets_version"
    const val PREF_DPI_PRESETS_JSON = "shield_dpi_presets_json"
    const val TELEGRAM_RESERVE_CHANNEL_URL = "https://t.me/s/taskovpn_reserve"

    /** 4-step cascade: jsDelivr -> GitHub Raw -> Telegram channel web preview -> Pages/Workers reserve. */
    val DPI_PRESETS_MIRRORS: List<String> = listOf(
        "https://cdn.jsdelivr.net/gh/murshahsinov-bit/vpn-constructor@main/shared/dpi_presets.json",
        "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/shared/dpi_presets.json",
        TELEGRAM_RESERVE_CHANNEL_URL,
        "https://$PAGES_HOST/shared/dpi_presets.json",
        "https://$SUBSCRIPTION_HOST/shared/dpi_presets.json",
    )
}
