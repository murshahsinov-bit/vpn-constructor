package com.v2ray.ang.shield

import com.v2ray.ang.BuildConfig
import java.net.URLEncoder

/**
 * Single source of truth for everything that is specific to this branded build.
 *
 * The client no longer ships with a shared subscription token. The panel URL is
 * derived from the signed licence (`SVS1…`) saved after activation, so one
 * user's licence never affects the others and no account is required.
 */
object ShieldConfig {

    /** RF-accessible Beget site/proxy. Also routed outside the tunnel when VPN is connected. */
    const val BEGET_HOST = "murshab0.beget.tech"
    const val SUBSCRIPTION_HOST = "taskovpn-edge.tabasaranbusinessman.workers.dev"

    /**
     * Public aliases/fallbacks. Beget is first (RF), then edge, then duckdns and mirrors.
     * All are routed outside the tunnel.
     */
    val PANEL_FALLBACK_HOSTS = listOf(
        "taskovpn-sub.pages.dev",
        SUBSCRIPTION_HOST,
        "taskovpn.duckdns.org",
        "taskovpn.212-193-3-178.nip.io",
        "tasko.212-193-3-178.nip.io",
        "taskovpn.212.193.3.178.sslip.io",
        "taskovpn-edge.pages.dev",
        "taskovpn.crabdance.com",
        "taskovpn.dedyn.io",
    )

    /**
     * Panel root. A build made with `-PSHIELD_PANEL_URL=http://127.0.0.1:8098`
     * talks to a local worker instead (adb reverse + emulator/device tests).
     */
    private val panelBase: String =
        BuildConfig.PANEL_URL.trim().ifBlank { "http://$BEGET_HOST" }

    /** Panel API root: licences, trial and pricing. */
    val PANEL_API_BASE_URL: String get() = panelBase

    /** Canonical panel first, then public aliases for network recovery. */
    val PANEL_API_BASE_URLS: List<String> = buildList {
        add("https://taskovpn-sub.pages.dev")
        add("https://$BEGET_HOST")
        add("http://$BEGET_HOST")
        add("https://$SUBSCRIPTION_HOST")
        add("https://taskovpn.duckdns.org")
        if (panelBase.isNotBlank()) add(panelBase)
        PANEL_FALLBACK_HOSTS.forEach { host ->
            val url = "https://$host"
            if (url !in this) add(url)
        }
    }.distinct()

    /** All panel domains (canonical + mirrors) for routing/failover checks. */
    val PANEL_DOMAINS: List<String> =
        (listOf("taskovpn-sub.pages.dev", BEGET_HOST, SUBSCRIPTION_HOST) + PANEL_FALLBACK_HOSTS).distinct()

    /** Happ/INCY share-link list root. */
    private val subscriptionBase: String get() = "$panelBase/sub"

    /** Happ-compatible TXT list (one share link per line). */
    const val SUBSCRIPTION_PATH = "auto_happ.txt"

    /** iOS-only Reality+Vision list, documented in HAPP_INCY.md. */
    const val SUBSCRIPTION_IOS_PATH = "incy.txt"

    /** Fixed MMKV key so re-launches update the same subscription instead of adding new ones. */
    const val SUBSCRIPTION_ID = "shield_default_subscription"

    /** Happ/INCY subscription URL for a paid or trial license. The only credential is the token. */
    fun licenseSubscriptionUrl(token: String, plmn: String? = null): String {
        val clean = token.trim()
        if (clean.isEmpty()) return ""
        val operator = ShieldOperatorDetector.normalizePlmn(plmn)
        val suffix = if (operator.isEmpty()) "" else "&operator=${URLEncoder.encode(operator, "UTF-8")}"
        return "$subscriptionBase/$SUBSCRIPTION_PATH?token=${URLEncoder.encode(clean, "UTF-8")}$suffix"
    }

    /** Deep link the bot and the activation page hand back to the app. */
    const val ACTIVATION_SCHEME = "taskovpn"

    /** Старые ссылки продолжают работать после переименования. */
    const val LEGACY_ACTIVATION_SCHEME = "shieldvpn"
    const val ACTIVATION_HOST = "activate"

    const val SUBSCRIPTION_TITLE = "TASKO VPN"

    /**
     * Free nodes die fast: re-download the subscription whenever the cached copy
     * is older than this. The aggregator refreshes the panel every hour.
     */
    const val SUBSCRIPTION_MAX_AGE_MINUTES = 15L

    /** Refresh the subscription in the background every 6 hours. */
    const val SUBSCRIPTION_UPDATE_INTERVAL_MINUTES = 360L

    /** MMKV preference keys. */
    const val PREF_BOOTSTRAPPED = "shield_bootstrapped"
    const val PREF_AUTO_CONNECT = "shield_auto_connect"

    /** Set once the first-launch latency race has picked a server. */
    const val PREF_SERVER_RANKED = "shield_server_ranked"

    /** Пользовательские домены, которые нужно маршрутизировать через VPN (в дополнение к встроенным). */
    const val PREF_MEDIA_PROXY_DOMAINS_CUSTOM = "shield_media_proxy_custom_domains"

    /** PLMN SIM-карты, определённый для операторского белого списка. */
    const val PREF_OPERATOR_PLMN = "shield_operator_plmn"
    const val PREF_OPERATOR_OPT_IN = "shield_operator_opt_in"

    // ----------------------------------------------------------------- YouTube

    /**
     * Hosts the Russian DPI throttles.
     *
     * They are always pinned to the VLESS outbound. A local `ciadpi` hop cannot
     * work here: ciadpi is a separate process, so its own sockets are captured by
     * the Xray tun, sniffed back to `youtube.com` and routed into ciadpi again --
     * an endless loop that hangs every video. The tunnel itself already bypasses
     * the DPI (the foreign node is not throttled), so pinning these hosts to the
     * proxy is both simpler and correct.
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

    /** Нормализует введённый пользователем домен: убирает схему, путь и `*`, отсекает мусор. */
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

    /** Приводит пользовательский домен к формату правила Xray (`domain:...`). */
    fun toRoutingDomain(raw: String): String {
        val value = normalizeCustomDomain(raw) ?: return ""
        return if (ROUTING_PREFIXES.any { value.startsWith(it, ignoreCase = true) }) value else "domain:$value"
    }

    /** Все домены для маршрутизации через VPN: встроенные + кастомные из настроек пользователя. */
    fun mediaProxyDomains(): List<String> =
        MEDIA_PROXY_DOMAINS + ShieldPrefs.mediaProxyDomainsCustom()
            .map(::toRoutingDomain)
            .filter { it.isNotEmpty() }

    // -------------------------------------------------------------- license

    /** Signed `SVS1…` token issued by the panel (trial or paid plan). */
    const val PREF_LICENSE_TOKEN = "shield_license_token"
    const val PREF_LICENSE_EXPIRES_AT = "shield_license_expires_at"
    const val PREF_LICENSE_PLAN = "shield_license_plan"
    const val PREF_LICENSE_DEVICE = "shield_license_device"
    const val PREF_LICENSE_TRIAL = "shield_license_trial"

    /** Random install id used only to rate-limit the free trial. */
    const val PREF_LICENSE_DEVICE_ID = "shield_license_device_id"

    /** Panel upgrade page shown when the trial is over or was already used. */
    const val BOT_URL = "https://t.me/taskovpnbot"

    /**
     * Data-plane probe endpoint, requested through the tunnel with a plain HTTP
     * GET. A successful SOCKS CONNECT alone is not enough: dead free nodes accept
     * the TCP handshake and then drop the payload.
     */
    const val HEALTH_HOST = "connectivitycheck.gstatic.com"
    const val HEALTH_PORT = 80
    const val HEALTH_PATH = "/generate_204"

    /** How long the daemon may take to report MSG_STATE_START_SUCCESS. */
    const val CONNECT_TIMEOUT_MS = 12_000L

    /** Health probe tuning (SOCKS CONNECT + HTTP GET through the tunnel). */
    const val PROBE_TIMEOUT_MS = 4_000
    const val PROBE_ATTEMPTS = 2
    const val PROBE_RETRY_DELAY_MS = 900L

    /** Real-internet probe through tun0 after the core reports a successful start. */
    const val INTERNET_PROBE_TIMEOUT_MS = 4_000L
    const val INTERNET_PROBE_ATTEMPTS = 2
    const val INTERNET_PROBE_RETRY_DELAY_MS = 700L

    /**
     * Stop after this many servers so a broken subscription cannot loop forever.
     * The list itself is not limited: every reachable node is tried.
     */
    const val MAX_FAILOVER_SERVERS = 200

    /** Grace period after a stop request before the next server is started. */
    const val STOP_GRACE_MS = 400L

    /**
     * Pre-connect reachability race: how many subscription servers to probe, how
     * many probes to run in parallel, and the per-probe timeout.
     *
     * The probe performs a TLS handshake with the node's own SNI (Reality falls
     * back to the impersonated site), so DPI-blocked nodes are dropped instead of
     * being tried one by one. Every node is probed: the limit only guards against
     * a pathological subscription.
     */
    const val LATENCY_PROBE_COUNT = 1000
    const val LATENCY_PARALLELISM = 32
    const val LATENCY_PROBE_TIMEOUT_MS = 3_000

    /** How many full rounds (fresh subscription on the second one) connect may run. */
    const val CONNECT_ROUNDS = 2

    // -------------------------------------------------------------- watchdog

    /** Background connectivity check while the tunnel is connected. */
    const val WATCHDOG_INTERVAL_MS = 20_000L

    /** Single watchdog probe timeout; kept short so a dead tunnel is noticed quickly. */
    const val WATCHDOG_PROBE_TIMEOUT_MS = 2_500L

    /** Consecutive failed watchdog probes before triggering failover. */
    const val WATCHDOG_FAILURES_BEFORE_FAILOVER = 2

    /** How long a watchdog-failed node stays deprioritized in Auto mode. */
    const val AUTO_QUARANTINE_MS = 5 * 60_000L

    // -------------------------------------------------------------- backup nodes

    /** Compact backup node list in the public repo; used only when panel hosts fail. */
    const val BACKUP_NODES_URL =
        "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/nodes_backup.txt"

    /** Per-device shuffled shards; every device starts from a different mirror. */
    val BACKUP_NODES_SHARDS: List<String> = (1..5).map { index ->
        "https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/generated/nodes_backup_$index.txt"
    }

    /** Shards first, canonical list kept as the final fallback. */
    val BACKUP_NODES_MIRRORS: List<String> = BACKUP_NODES_SHARDS + BACKUP_NODES_URL
}
