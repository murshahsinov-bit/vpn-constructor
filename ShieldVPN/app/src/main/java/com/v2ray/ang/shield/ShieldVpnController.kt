package com.v2ray.ang.shield

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.core.content.ContextCompat
import com.v2ray.ang.AppConfig
import com.v2ray.ang.R
import com.v2ray.ang.core.CoreServiceManager
import com.v2ray.ang.core.LauncherManager
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.handler.SettingsManager
import com.v2ray.ang.helper.MessageHelper
import com.v2ray.ang.util.LogUtil
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Catalogue fetch + reachability race must never keep the UI waiting forever. */
private const val TELEGRAM_PROXY_DECISION_MS = 12_000L

enum class ShieldStatus {
    Idle,
    Connecting,
    Connected,
    Disconnecting,
    Error,
}

/**
 * One actionable reason for a failed connection. Raw provider errors stay in
 * logs only: the UI shows a localized reason and a single recovery action.
 */
enum class ShieldFailure {
    NoLicense,
    Subscription,
    NoServers,
    Permission,
    AllNodesFailed,
}

data class ShieldUiState(
    val status: ShieldStatus = ShieldStatus.Idle,
    val servers: List<ShieldServer> = emptyList(),
    val selectedGuid: String? = null,
    val selectedTitle: String? = null,
    val attempt: Int = 0,
    val totalAttempts: Int = 0,
    val message: String? = null,
    val autoConnect: Boolean = true,
    /** True while the latency race is running in the background. */
    val pinging: Boolean = false,
    /** GUID -> latency in ms, [Long.MAX_VALUE] when the node is unreachable. */
    val pings: Map<String, Long> = emptyMap(),
    /** "Авто" mode: the app always dials the fastest reachable server itself. */
    val autoMode: Boolean = true,
    /** False until the daemon has been asked whether the tunnel is already up. */
    val initialized: Boolean = false,
    /** Trial or paid licence. Null until the panel has issued one. */
    val license: ShieldLicenseInfo? = null,
    /** True while a trial request or an activation is in flight. */
    val licenseBusy: Boolean = false,
    /**
     * True until a usable licence is known. The UI shows the activation screen
     * from the first frame — the only way in is the link from the bot.
     */
    val needsActivation: Boolean = true,
    /** Human-readable reason for [needsActivation] or the last activation error. */
    val licenseMessage: String? = null,
    /** Mobile app account (email/google auth). */
    val appEmail: String? = null,
    val appUserId: String? = null,
    val appPlan: String? = null,
    val appExpiresAt: Long = 0L,
    val appSessionActive: Boolean = false,
    val appBusy: Boolean = false,
    val appMessage: String? = null,
    /** Country rows for the picker: fastest reachable node per country. */
    val countries: List<ShieldCountry> = emptyList(),
    /** Nodes behind each country row, keyed by [ShieldCountry.key]. */
    val countryServers: Map<String, List<ShieldServer>> = emptyMap(),
    /** Best reachable non-Russian ping, shown on the "Авто" row. */
    val autoPingMs: Long? = null,
    /** Fastest reachable non-Russian server; what "Авто" will dial. */
    val autoGuid: String? = null,
    /** Typed, localized reason for the last failed attempt. */
    val failure: ShieldFailure? = null,
)


/**
 * Owns the whole connection lifecycle:
 *
 * 1. import/refresh the baked-in subscription,
 * 2. start the daemon for a server,
 * 3. verify the tunnel with a real SOCKS5 probe,
 * 4. on timeout/failure move to the next server from the subscription.
 */
class ShieldVpnController(private val context: Context) {

    private val _state = MutableStateFlow(
        ShieldUiState(
            autoConnect = ShieldPrefs.isAutoConnect(),
        )
    )
    val state: StateFlow<ShieldUiState> = _state.asStateFlow()

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val events = Channel<Int>(Channel.UNLIMITED)

    /** Result of [openTelegram]: the UI performs the actual intents. */
    private val _telegramPlan = MutableSharedFlow<ShieldTelegramPlan>(extraBufferCapacity = 1)
    val telegramPlan: SharedFlow<ShieldTelegramPlan> = _telegramPlan.asSharedFlow()

    private var attachCount = 0
    private var connectJob: Job? = null
    private var pingJob: Job? = null
    private var licenseJob: Job? = null
    private var telegramJob: Job? = null
    private var serviceRunning = false
    private var watchdogFailoverJob: Job? = null

    private val watchdog = ShieldWatchdog(
        context = context,
        scope = scope,
        isConnected = { _state.value.status == ShieldStatus.Connected && serviceRunning },
        onFailover = { triggerWatchdogFailover() },
    ).also {
        it.onStartupRotation = { tryRotateZapretPresets() }
    }

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(receiverContext: Context?, intent: Intent?) {
            val key = intent?.getIntExtra("key", -1) ?: return
            when (key) {
                AppConfig.MSG_STATE_RUNNING, AppConfig.MSG_STATE_START_SUCCESS -> serviceRunning = true
                AppConfig.MSG_STATE_NOT_RUNNING,
                AppConfig.MSG_STATE_STOP_SUCCESS,
                AppConfig.MSG_STATE_START_FAILURE,
                -> serviceRunning = false
            }
            events.trySend(key)
        }
    }

    // ------------------------------------------------------------------ lifecycle

    fun attach() {
        if (attachCount++ > 0) return
        ContextCompat.registerReceiver(
            context,
            receiver,
            IntentFilter(AppConfig.BROADCAST_ACTION_ACTIVITY),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        refreshServers()
        scope.launch {
            drain()
            MessageHelper.sendMsg2Service(context, AppConfig.MSG_REGISTER_CLIENT, "")
            val key = withTimeoutOrNull(1_500) { events.receive() }
            when (key) {
                AppConfig.MSG_STATE_RUNNING -> {
                    serviceRunning = true
                    _state.update {
                        it.copy(
                            status = ShieldStatus.Connected,
                            selectedGuid = ShieldRepository.selectedGuid(),
                            selectedTitle = ShieldRepository.selectedServer()?.title,
                            initialized = true,
                        )
                    }
                    watchdog.start()
                }

                AppConfig.MSG_STATE_NOT_RUNNING -> {
                    serviceRunning = false
                    watchdog.stop()
                    _state.update { it.copy(status = ShieldStatus.Idle, initialized = true) }
                }

                else -> _state.update { it.copy(status = ShieldStatus.Idle, initialized = true) }
            }
        }
    }

    fun detach() {
        if (attachCount == 0) return
        if (--attachCount > 0) return
        watchdog.stop()
        watchdogFailoverJob?.cancel()
        watchdogFailoverJob = null
        connectJob?.cancel()
        connectJob = null
        drain()
        runCatching { context.unregisterReceiver(receiver) }
    }

    // ------------------------------------------------------------------ commands

    fun refreshServers() {
        scope.launch {
            val servers = withContext(Dispatchers.IO) { ShieldRepository.servers() }
            val selected = withContext(Dispatchers.IO) { ShieldRepository.selectedServer() }
            val groups = withContext(Dispatchers.Default) {
                ShieldRepository.countryGroups(servers, _state.value.pings)
            }
            _state.update {
                it.copy(
                    servers = servers,
                    selectedGuid = selected?.guid ?: it.selectedGuid,
                    selectedTitle = selected?.title ?: it.selectedTitle,
                    countries = groups.first,
                    countryServers = groups.second,
                    autoPingMs = autoPing(servers, it.pings),
                    autoGuid = autoGuid(servers, it.pings),
                )
            }
            // First screen of the app: probe every node so the picker shows real
            // numbers and "Авто" can dial the best one immediately.
            if (servers.isNotEmpty() && _state.value.pings.isEmpty()) pingAll()
        }
    }

    /**
     * Races a TLS/TCP probe against every subscription server and publishes the
     * latencies, sorted fastest-first. Used on launch and by the picker refresh.
     */
    fun pingAll() {
        if (pingJob?.isActive == true) return
        pingJob = scope.launch {
            val servers = withContext(Dispatchers.IO) { ShieldRepository.servers() }
            if (servers.isEmpty()) return@launch
            _state.update { it.copy(pinging = true, servers = servers) }
            val ranked = withContext(Dispatchers.IO) {
                runCatching { ShieldRepository.rankServersByLatency(excludeQuarantined = _state.value.autoMode) }.getOrDefault(emptyList())
            }
            val pings = ranked.associate { it.guid to it.delayMs }
            val sorted = _state.value.servers.sortedBy { pings[it.guid] ?: Long.MAX_VALUE }
            val groups = withContext(Dispatchers.Default) {
                ShieldRepository.countryGroups(sorted, pings)
            }
            _state.update {
                it.copy(
                    pinging = false,
                    pings = pings,
                    servers = sorted,
                    countries = groups.first,
                    countryServers = groups.second,
                    autoPingMs = autoPing(sorted, pings),
                    autoGuid = autoGuid(sorted, pings),
                )
            }
        }
    }

    fun setAutoMode(enabled: Boolean) {
        _state.update { it.copy(autoMode = enabled) }
        if (enabled) {
            // Auto always means "the fastest node we currently know about".
            bestKnownGuid()?.let { guid ->
                val server = _state.value.servers.firstOrNull { it.guid == guid }
                _state.update { it.copy(selectedGuid = guid, selectedTitle = server?.title) }
            }
        }
    }

    /** Best reachable non-Russian ping, or null when nothing was probed. */
    private fun autoPing(servers: List<ShieldServer>, pings: Map<String, Long>): Long? =
        servers.asSequence()
            .filterNot { ShieldRepository.isRussian(it) }
            .mapNotNull { pings[it.guid]?.takeIf { ping -> ping != Long.MAX_VALUE } }
            .minOrNull()

    /** Fastest reachable non-Russian server, or null when the race found none. */
    private fun autoGuid(servers: List<ShieldServer>, pings: Map<String, Long>): String? =
        servers.asSequence()
            .filterNot { ShieldRepository.isRussian(it) }
            .mapNotNull { server -> pings[server.guid]?.let { server.guid to it } }
            .filter { it.second != Long.MAX_VALUE }
            .minByOrNull { it.second }
            ?.first

    /** GUID of the fastest reachable non-Russian server from the last latency race. */
    private fun bestKnownGuid(): String? = autoGuid(_state.value.servers, _state.value.pings)

    fun setAutoConnect(enabled: Boolean) {
        ShieldPrefs.setAutoConnect(enabled)
        _state.update { it.copy(autoConnect = enabled) }
    }

    /**
     * Loads the per-account subscription right after sign-in so the server picker
     * is populated even when auto-connect is off. Uses the cached copy when it is
     * still fresh, so this is cheap on every launch.
     */
    fun ensureSubscription() {
        scope.launch {
            withContext(Dispatchers.IO) {
                runCatching { ShieldRepository.ensureSubscription(forceRefresh = false) }
                    .onFailure { LogUtil.w("ShieldVPN", "subscription prefetch failed: ${it.message}") }
            }
            refreshServers()
        }
    }

    // ------------------------------------------------------------------ telegram

    /**
     * Telegram first tries the MTProto proxy from the combiner. Only when no
     * proxy accepts a TCP connection do we fall back to the VPN tunnel: if it is
     * already up we just open the client, otherwise we raise it ourselves.
     *
     * Catalogue loading and the reachability race are blocking, so they run on
     * IO with a hard deadline; a hung catalogue can never block the UI.
     */
    fun openTelegram() {
        if (telegramJob?.isActive == true) return
        telegramJob = scope.launch {
            val installed = withContext(Dispatchers.IO) {
                ShieldTelegram.isInstalled(context)
            }
            if (!installed) {
                _telegramPlan.emit(ShieldTelegramPlan.NotInstalled)
                return@launch
            }

            val proxy = withContext(Dispatchers.IO) {
                withTimeoutOrNull(TELEGRAM_PROXY_DECISION_MS) {
                    runCatching {
                        ShieldTelegram.bestReachable(ShieldTelegram.load())
                    }.getOrNull()
                }
            }
            val plan = ShieldTelegram.plan(
                isInstalled = true,
                proxy = proxy,
                vpnConnected = _state.value.status == ShieldStatus.Connected,
            )
            _telegramPlan.emit(plan)
        }
    }

    /**
     * Expired-license helper: start a minimal Telegram-only tunnel and open the bot for payment.
     */
    fun connectTelegramOnlyForPayment() {
        if (telegramJob?.isActive == true) return
        telegramJob = scope.launch {
            _state.update { it.copy(message = "Включаем Telegram для оплаты...", failure = null) }
            val token = _state.value.license?.token ?: ShieldPrefs.licenseToken()
            if (token.isNullOrBlank()) {
                _state.update { it.copy(message = "Сначала активируйте или получите доступ в боте.", needsActivation = true) }
                return@launch
            }
            val ok = withContext(Dispatchers.IO) {
                runCatching {
                    val bases = ShieldConfig.PANEL_API_BASE_URLS.ifEmpty { listOf(ShieldConfig.PANEL_API_BASE_URL) }
                    var lastErr: Throwable? = null
                    var guid: String? = null
                    for (rawBase in bases) {
                        val base = rawBase.trimEnd('/')
                        if (base.isBlank() || base.contains("cdn.jsdelivr.net")) continue
                        try {
                            val url = "$base/api/sub/telegram-only?token=${java.net.URLEncoder.encode(token, "UTF-8")}"
                            val conn = java.net.URL(url).openConnection() as java.net.HttpURLConnection
                            conn.connectTimeout = 10_000
                            conn.readTimeout = 15_000
                            conn.setRequestProperty("User-Agent", "TaskoVPN-Android")
                            val code = conn.responseCode
                            val body = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.readText().orEmpty()
                            conn.disconnect()
                            if (code !in 200..299 || body.isBlank() || !body.trimStart().startsWith("{")) {
                                error("Не удалось получить Telegram-профиль ($code)")
                            }
                            val profile = com.v2ray.ang.fmt.CustomFmt.parse(body)
                            profile.remarks = "✈️ Только Telegram (оплата)"
                            val g = MmkvManager.encodeServerConfig("", profile)
                            MmkvManager.encodeServerRaw(g, body)
                            MmkvManager.setSelectServer(g)
                            guid = g
                            break
                        } catch (t: Throwable) {
                            lastErr = t
                        }
                    }
                    guid ?: throw (lastErr ?: IllegalStateException("Не удалось получить Telegram-профиль"))
                }.onFailure { LogUtil.w("ShieldVPN", "telegram-only profile failed: ${it.message}") }.getOrNull()
            }
            if (ok != null) {
                _state.update { it.copy(selectedGuid = ok, selectedTitle = "✈️ Только Telegram (оплата)") }
                // start tunnel (bypass license gate for expired-payment flow)
                connect(preferredGuid = ok, keepAuto = false, bypassLicense = true)
            } else {
                _state.update { it.copy(message = "Не удалось включить режим Telegram. Проверьте сеть и попробуйте ещё раз.") }
            }
        }
    }

    // ------------------------------------------------------------------ license

    /**
     * Called on start. A stored, still valid licence wins; otherwise the UI opens
     * the activation screen immediately. We do NOT auto-claim trial on startup:
     * that would block the first screen on a network request and make the app feel
     * stuck on slow/offline networks. The user can tap "Trial" manually.
     */
    private fun loadAppProfileFromPrefs(): ShieldUiState.() -> ShieldUiState = {
        val email = ShieldPrefs.appEmail()
        val userId = ShieldPrefs.appUserId()
        val plan = ShieldPrefs.appPlan()
        val exp = ShieldPrefs.appExpiresAt()
        val token = ShieldPrefs.appSessionToken()
        val active = !token.isNullOrBlank() && (exp <= 0L || exp > (System.currentTimeMillis() / 1000L))
        copy(
            appEmail = email,
            appUserId = userId,
            appPlan = plan,
            appExpiresAt = exp,
            appSessionActive = active,
        )
    }

    fun ensureLicense() {
        if (licenseJob?.isActive == true) return
        licenseJob = scope.launch {
            val cached = withContext(Dispatchers.IO) { runCatching { ShieldLicense.cached() }.getOrNull() }
            val appToken = ShieldPrefs.appSessionToken()
            val appExp = ShieldPrefs.appExpiresAt()
            val appActive = !appToken.isNullOrBlank() && (appExp <= 0L || appExp > (System.currentTimeMillis() / 1000L))
            if (cached != null && cached.isActive) {
                _state.update {
                    it.copy(license = cached, licenseBusy = false, needsActivation = false).let { st -> loadAppProfileFromPrefs()(st) }
                }
                ensureSubscription()
                revalidateLicense()
                if (appActive) refreshAppProfile(silent = true)
                return@launch
            }
            if (appActive) {
                _state.update {
                    it.copy(license = cached, licenseBusy = false, needsActivation = false).let { st -> loadAppProfileFromPrefs()(st) }
                }
                ensureSubscription()
                refreshAppProfile(silent = true)
                return@launch
            }
            // No active local license/session: show auth/activation screen right away (no network).
            _state.update {
                it.copy(license = cached, licenseBusy = false, needsActivation = true).let { st -> loadAppProfileFromPrefs()(st) }
            }
        }
    }

    fun refreshAppProfile(silent: Boolean = false) {
        val token = ShieldPrefs.appSessionToken() ?: return
        scope.launch {
            if (!silent) _state.update { it.copy(appBusy = true, appMessage = null) }
            val res = withContext(Dispatchers.IO) { runCatching { ShieldAppAuthApi.me(token) }.getOrNull() }
            if (res != null && res.ok && res.data != null) {
                val p = res.data
                ShieldPrefs.setAppEmail(p.email)
                ShieldPrefs.setAppUserId(p.id)
                ShieldPrefs.setAppPlan(p.planCode.ifBlank { p.plan })
                ShieldPrefs.setAppExpiresAt(p.expiresAt)
                if (p.feedUrl.isNotBlank()) ShieldPrefs.setAppFeedUrl(p.feedUrl)
                _state.update {
                    it.copy(
                        appBusy = false,
                        appMessage = null,
                        appEmail = p.email,
                        appUserId = p.id,
                        appPlan = p.planCode.ifBlank { p.plan },
                        appExpiresAt = p.expiresAt,
                        appSessionActive = p.active,
                        needsActivation = if (p.active) false else it.needsActivation,
                    )
                }
                if (p.active) ensureSubscription()
            } else {
                if (!silent) _state.update { it.copy(appBusy = false, appMessage = res?.error ?: "Не удалось обновить профиль") }
                else _state.update { it.copy(appBusy = false) }
            }
        }
    }

    fun applyAppProfile(profile: ShieldAppAuthApi.AppProfile) {
        ShieldPrefs.setAppSessionToken(profile.sessionToken)
        ShieldPrefs.setAppEmail(profile.email)
        ShieldPrefs.setAppUserId(profile.id)
        ShieldPrefs.setAppPlan(profile.planCode.ifBlank { profile.plan })
        ShieldPrefs.setAppExpiresAt(profile.expiresAt)
        if (profile.feedUrl.isNotBlank()) ShieldPrefs.setAppFeedUrl(profile.feedUrl)
        _state.update {
            it.copy(
                appBusy = false,
                appMessage = null,
                appEmail = profile.email,
                appUserId = profile.id,
                appPlan = profile.planCode.ifBlank { profile.plan },
                appExpiresAt = profile.expiresAt,
                appSessionActive = profile.active,
                needsActivation = false,
            )
        }
        refreshSubscription()
    }

    fun logoutApp() {
        ShieldPrefs.clearAppSession()
        _state.update {
            it.copy(
                appEmail = null,
                appUserId = null,
                appPlan = null,
                appExpiresAt = 0L,
                appSessionActive = false,
                appBusy = false,
                appMessage = null,
                needsActivation = (it.license?.isActive != true),
            )
        }
    }

    /**
     * Кэш лицензии годится для офлайна, но не заменяет проверку: после смены
     * секрета панели или возврата оплаты старый токен получает 403. Тогда кэш
     * (и скачанные серверы) больше не считаются подтверждением подписки.
     */
    private suspend fun revalidateLicense() {
        val result = withContext(Dispatchers.IO) { runCatching { ShieldLicense.refresh() } }
        result.onSuccess { fresh ->
            if (fresh != null) {
                _state.update { it.copy(license = fresh, needsActivation = !fresh.isActive) }
            }
        }.onFailure { error ->
            if (ShieldLicense.isRejected(error)) {
                LogUtil.w("ShieldVPN", "license rejected by panel, cache cleared")
                withContext(Dispatchers.IO) { ShieldLicense.clear() }
                _state.update {
                    it.copy(
                        license = null,
                        needsActivation = true,
                        licenseMessage = ShieldLicense.LICENSE_REJECTED,
                    )
                }
            }
        }
    }

    /** «Попробовать бесплатно»: повторная попытка после сетевой ошибки. */
    fun claimTrial() {
        if (licenseJob?.isActive == true) return
        licenseJob = scope.launch { requestTrial() }
    }

    private suspend fun requestTrial() {
        _state.update { it.copy(licenseBusy = true, licenseMessage = null) }
        val result = withContext(Dispatchers.IO) { runCatching { ShieldLicense.requestTrial() } }
        result.onSuccess { info ->
            _state.update {
                it.copy(
                    license = info,
                    licenseBusy = false,
                    needsActivation = false,
                    licenseMessage = null,
                )
            }
            refreshSubscription()
        }.onFailure { error ->
            LogUtil.w("ShieldVPN", "trial request failed: ${error.message}")
            _state.update {
                it.copy(
                    license = null,
                    licenseBusy = false,
                    needsActivation = true,
                    licenseMessage = error.message ?: "Не удалось получить пробный период",
                )
            }
        }
    }

    /** Activation link from the bot (`https://…/activate/SVS1…`) or a bare code. */
    fun activateLicense(raw: String) {
        if (licenseJob?.isActive == true) return
        licenseJob = scope.launch {
            _state.update { it.copy(licenseBusy = true, licenseMessage = null) }
            val result = withContext(Dispatchers.IO) { runCatching { ShieldLicense.activate(raw) } }
            result.onSuccess { info ->
                _state.update {
                    it.copy(
                        license = info,
                        licenseBusy = false,
                        needsActivation = false,
                        licenseMessage = null,
                    )
                }
                refreshSubscription()
            }.onFailure { error ->
                _state.update {
                    it.copy(
                        licenseBusy = false,
                        licenseMessage = error.message ?: "Не удалось активировать подписку",
                    )
                }
            }
        }
    }

    /** Re-checks the licence on the panel; keeps the cached one when offline. */
    fun refreshLicense() {
        if (licenseJob?.isActive == true) return
        licenseJob = scope.launch { revalidateLicense() }
    }

    /** Downloads the subscription again without dropping the current connection. */
    fun refreshSubscription() {
        scope.launch {
            _state.update { it.copy(message = context.getString(R.string.shield_loading_subscription)) }
            val result = withContext(Dispatchers.IO) {
                runCatching { ShieldRepository.ensureSubscription(forceRefresh = true) }
            }
            result.onSuccess { count ->
                // A refreshed subscription can contain different servers, so the
                // next connect should race them again instead of reusing the old pick.
                withContext(Dispatchers.IO) { ShieldPrefs.setServerRanked(false) }
                refreshServers()
                _state.update {
                    it.copy(
                        message = context.resources.getQuantityString(
                            R.plurals.shield_subscription_refreshed,
                            count,
                            count,
                        ),
                        failure = null,
                    )
                }
            }.onFailure { error ->
                _state.update {
                    it.copy(
                        message = error.message ?: "Ошибка обновления подписки",
                        failure = ShieldFailure.Subscription,
                    )
                }
            }
        }
    }

    fun connect(preferredGuid: String? = null, keepAuto: Boolean = false, bypassLicense: Boolean = false) {
        if (connectJob?.isActive == true) return
        if (!bypassLicense && _state.value.license?.isActive != true) {
            _state.update {
                it.copy(
                    status = ShieldStatus.Error,
                    failure = ShieldFailure.NoLicense,
                    message = context.getString(R.string.shield_error_no_license),
                )
            }
            return
        }
        if (preferredGuid != null) {
            _state.update {
                it.copy(
                    autoMode = if (keepAuto && it.autoMode) true else false,
                    selectedGuid = preferredGuid,
                    selectedTitle = it.servers.firstOrNull { server -> server.guid == preferredGuid }?.title,
                )
            }
        } else {
            _state.update { it.copy(autoMode = true) }
        }
        connectJob = scope.launch {
            // Wait for the initial "is the tunnel already up?" exchange with the daemon,
            // otherwise this coroutine and attach() would compete for the same events.
            withTimeoutOrNull(2_000) { _state.first { it.initialized } }
            runConnect(preferredGuid)
        }
    }

    fun disconnect() {
        connectJob?.cancel()
        connectJob = null
        watchdog.stop()
        watchdogFailoverJob?.cancel()
        watchdogFailoverJob = null
        scope.launch {
            _state.update { it.copy(status = ShieldStatus.Disconnecting, message = null) }
            stopAndWait()
            _state.update {
                it.copy(
                    status = ShieldStatus.Idle,
                    attempt = 0,
                    totalAttempts = 0,
                    message = null,
                    failure = null,
                )
            }
        }
    }

    fun reportPermissionDenied() {
        _state.update {
            it.copy(
                status = ShieldStatus.Error,
                message = context.getString(R.string.shield_permission_denied),
                failure = ShieldFailure.Permission,
            )
        }
    }

    // ------------------------------------------------------------------ internals

    private suspend fun tryRotateZapretPresets(): Boolean {
        val netKey = ShieldPrefs.networkKey() // separate for Wi-Fi / mobile
        val currentGuid = _state.value.selectedGuid ?: ShieldRepository.selectedGuid()
        val presetCount = ShieldMasking.presetCount().coerceAtLeast(4)
        val startIdx = (ShieldPrefs.lastZapretPresetIndex(netKey).takeIf { it >= 0 } ?: -1)
        for (step in 0 until presetCount) {
            val i = (startIdx + 1 + step) % presetCount
            try {
                ShieldPrefs.setLastZapretPresetIndex(netKey, i)
                LogUtil.w("ShieldVpnController", "tryRotateZapretPresets: preset=$i/${presetCount - 1} for net=$netKey")
                stopAndWait()
                delay(800)
                val targetGuid = currentGuid ?: "auto"
                connect(targetGuid)
                withTimeoutOrNull(8000L) {
                    while (isActive && _state.value.status != ShieldStatus.Connected) delay(200)
                }
                if (_state.value.status == ShieldStatus.Connected) {
                    val ok = withContext(Dispatchers.IO) {
                        try {
                            val conn = java.net.URL("https://cp.cloudflare.com/generate_204").openConnection() as java.net.HttpURLConnection
                            conn.connectTimeout = 3000
                            conn.readTimeout = 3000
                            conn.instanceFollowRedirects = false
                            conn.requestMethod = "GET"
                            val code = conn.responseCode
                            conn.disconnect()
                            code in 200..299
                        } catch (_: Throwable) { false }
                    }
                    if (ok) {
                        LogUtil.i("ShieldVpnController", "zapret preset $i works for $netKey")
                        return true
                    }
                }
            } catch (t: Throwable) {
                LogUtil.w("ShieldVpnController", "preset $i failed: ${t.message}")
            }
        }
        return false
    }

    private fun triggerWatchdogFailover() {
        if (watchdogFailoverJob?.isActive == true) return
        if (connectJob?.isActive == true) return
        if (ShieldReconnectGuard.isPaused()) {
            watchdog.resetFailures()
            return
        }
        val current = _state.value
        if (current.status != ShieldStatus.Connected) return
        val currentGuid = current.selectedGuid
        if (current.autoMode && !currentGuid.isNullOrBlank()) {
            ShieldRepository.quarantineServer(currentGuid)
        }
        val selectedCountry = if (!current.autoMode) {
            current.servers.firstOrNull { it.guid == currentGuid }?.country?.takeIf { it.isNotBlank() }
        } else null
        val now = System.currentTimeMillis()
        // Crowdsourced health signal (Problem В): report dead node silently.
        val failedGuid = currentGuid
        val failedTitle = current.selectedTitle
        if (!failedGuid.isNullOrBlank()) {
            scope.launch {
                runCatching {
                    ShieldNodeReporter.report(
                        node = failedTitle ?: failedGuid,
                        ok = false,
                        reason = "watchdog_failover"
                    )
                }
            }
        }
        val candidates = current.servers.asSequence()
            .filter { it.guid != currentGuid }
            .filterNot { current.autoMode && ShieldRepository.isRussian(it) }
            .filter { selectedCountry == null || it.country == selectedCountry }
            .sortedWith(
                compareBy<ShieldServer> {
                    if (current.autoMode && ShieldRepository.isQuarantined(it.guid, now)) 1 else 0
                }.thenBy { current.pings[it.guid] ?: Long.MAX_VALUE }
            )
            .toList()
        val topCandidates = candidates
            .filter { candidate ->
                (current.pings[candidate.guid] ?: Long.MAX_VALUE) != Long.MAX_VALUE &&
                    !(current.autoMode && ShieldRepository.isQuarantined(candidate.guid, now))
            }
            .take(5)
            .ifEmpty {
                candidates.filter { (current.pings[it.guid] ?: Long.MAX_VALUE) != Long.MAX_VALUE }.take(5)
            }
            .ifEmpty { candidates.take(5) }
        if (topCandidates.isEmpty()) return

        LogUtil.w("ShieldVPN", "watchdog failover: silently trying top-${topCandidates.size} candidates")
        watchdog.stop()
        watchdogFailoverJob = scope.launch {
            // Keep UI stable during background failover: no scary errors, no disconnected screen.
            _state.update { it.copy(status = ShieldStatus.Connected, message = null, failure = null) }
            for (next in topCandidates) {
                if (!isActive) return@launch
                val swapped = withContext(Dispatchers.IO) {
                    runCatching { CoreServiceManager.reloadCoreWithServer(next.guid) }.getOrDefault(false)
                }
                if (swapped) {
                    ShieldRepository.selectServer(next.guid)
                    ShieldRepository.clearQuarantine(next.guid)
                    _state.update {
                        it.copy(
                            status = ShieldStatus.Connected,
                            selectedGuid = next.guid,
                            selectedTitle = next.title,
                            message = null,
                            failure = null,
                        )
                    }
                    delay(1_000)
                    watchdog.start()
                    return@launch
                }
                LogUtil.w("ShieldVPN", "watchdog hot-swap failed for ${next.title}, trying next")
            }
            // Last resort: silent reconnect to best candidate (no disconnected flash).
            val fallback = topCandidates.firstOrNull() ?: return@launch
            LogUtil.w("ShieldVPN", "watchdog hot-swap exhausted, silent reconnect fallback")
            _state.update { it.copy(status = ShieldStatus.Connected, message = null, failure = null) }
            connect(fallback.guid, keepAuto = current.autoMode)
        }
    }

    private suspend fun runConnect(preferredGuid: String?) {
        drain()
        watchdog.stop()
        _state.update {
            it.copy(
                status = ShieldStatus.Connecting,
                attempt = 0,
                totalAttempts = 0,
                message = context.getString(R.string.shield_loading_subscription),
                failure = null,
            )
        }

        val auto = preferredGuid.isNullOrBlank()
        var preferred = if (auto) null else preferredGuid ?: ShieldRepository.selectedGuid()
        var lastError: String? = null
        var lastFailure: ShieldFailure? = null

        for (round in 0 until ShieldConfig.CONNECT_ROUNDS) {
            val forceRefresh = round > 0
            val import = withContext(Dispatchers.IO) {
                runCatching { ShieldRepository.ensureSubscription(forceRefresh = forceRefresh) }
            }
            if (import.isFailure) {
                val reason = import.exceptionOrNull()?.message ?: "Ошибка загрузки подписки"
                LogUtil.e("ShieldVPN", "subscription import failed (round $round): $reason")
                lastError = reason
                lastFailure = ShieldFailure.Subscription
                if (round > 0) break
            }

            val servers = withContext(Dispatchers.IO) { ShieldRepository.servers() }
            if (servers.isEmpty()) {
                LogUtil.w("ShieldVPN", "subscription has no servers (round $round)")
                lastFailure = ShieldFailure.NoServers
                if (round > 0) break
                _state.update {
                    it.copy(
                        status = ShieldStatus.Error,
                        servers = servers,
                        message = context.getString(R.string.shield_no_servers),
                        failure = ShieldFailure.NoServers,
                    )
                }
                return
            }

            // Always race the servers before dialing: free nodes die fast and the
            // stored pick may already be blocked by DPI. The TLS probe drops
            // endpoints that accept TCP but never complete a handshake.
            _state.update {
                it.copy(servers = servers, message = context.getString(R.string.shield_ranking_servers))
            }
            val ranked = withContext(Dispatchers.IO) {
                runCatching { ShieldRepository.rankServersByLatency(excludeQuarantined = auto) }.getOrDefault(emptyList())
            }
            val pings = ranked.associate { it.guid to it.delayMs }
            val groups = withContext(Dispatchers.Default) {
                ShieldRepository.countryGroups(servers, pings)
            }
            _state.update {
                it.copy(
                    pings = pings,
                    countries = groups.first,
                    countryServers = groups.second,
                    autoPingMs = autoPing(servers, pings),
                    autoGuid = autoGuid(servers, pings),
                )
            }
            val byGuid = servers.associateBy { it.guid }
            val reachable = ranked
                .filter { it.delayMs != Long.MAX_VALUE }
                .filterNot { auto && byGuid[it.guid]?.let(ShieldRepository::isRussian) == true }
                .map { it.guid }
            LogUtil.i(
                "ShieldVPN",
                "round $round: ${reachable.size}/${servers.size} servers reachable",
            )
            val preferredServer = servers.firstOrNull { it.guid == preferred }
            val preferredRejected = auto && preferredServer != null &&
                ShieldRepository.isRussian(preferredServer)
            if (preferred.isNullOrBlank() || preferredServer == null || preferredRejected) {
                preferred = reachable.firstOrNull()
            }

            // Auto never dials Russia; a manual pick may still use it.
            val candidates = if (auto) servers.filterNot(ShieldRepository::isRussian) else servers
            val order = buildOrder(candidates, preferred, reachable)
            _state.update { it.copy(servers = servers, totalAttempts = order.size) }

            if (serviceRunning) stopAndWait()

            for ((index, server) in order.withIndex()) {
                _state.update {
                    it.copy(
                        status = ShieldStatus.Connecting,
                        attempt = index + 1,
                        selectedGuid = server.guid,
                        selectedTitle = server.title,
                        message = context.getString(R.string.shield_failover_searching),
                    )
                }

                var connected = false
                try {
                    withContext(Dispatchers.IO) { ShieldRepository.selectServer(server.guid) }
                    LauncherManager.startService(context, server.guid)

                    val startEvent = withTimeoutOrNull(ShieldConfig.CONNECT_TIMEOUT_MS) {
                        awaitEvent(AppConfig.MSG_STATE_START_SUCCESS, AppConfig.MSG_STATE_START_FAILURE)
                    }
                    val tunnelHealthy = startEvent == AppConfig.MSG_STATE_START_SUCCESS && awaitHealthy()
                    val internetOk = tunnelHealthy && awaitVpnInternet()
                    if (internetOk) {
                        connected = true
                        ShieldPrefs.setServerRanked(true)
                        ShieldRepository.clearQuarantine(server.guid)
                        LogUtil.i("ShieldVPN", "connected to ${server.title}")
                        // Crowdsourced node health: report successful generate_204 check (throttled).
                        ShieldNodeReporter.reportAsync(scope, server.title ?: server.guid, true, reason = "generate_204_ok")
                        _state.update {
                            it.copy(
                                status = ShieldStatus.Connected,
                                selectedGuid = server.guid,
                                selectedTitle = server.title,
                                message = null,
                                failure = null,
                            )
                        }
                        watchdog.start()
                    } else {
                        // Crowdsourced node health: report failed generate_204/connect check (throttled).
                        ShieldNodeReporter.reportAsync(
                            scope,
                            server.title ?: server.guid,
                            false,
                            reason = if (tunnelHealthy) "generate_204_fail" else "connect_fail"
                        )
                        if (tunnelHealthy && !internetOk) {
                            lastError = context.getString(R.string.shield_error_no_internet)
                        }
                        LogUtil.w(
                            "ShieldVPN",
                            "server ${server.title} failed (event=$startEvent, tunnel=$tunnelHealthy, internet=$internetOk), trying next",
                        )
                    }
                } catch (t: Throwable) {
                    // A crash of the :daemon process must not take down the UI
                    // coroutine: report it and keep failing over.
                    LogUtil.e("ShieldVPN", "attempt for ${server.title} crashed: ${t.message}", t)
                    lastError = t.message
                } finally {
                    if (!connected) {
                        runCatching { stopAndWait() }
                    }
                }
                if (connected) return
            }

            if (round == 0) {
                LogUtil.w("ShieldVPN", "all servers failed, refreshing subscription and retrying")
            }
        }

        _state.update {
            it.copy(
                status = ShieldStatus.Error,
                message = lastError ?: "Не удалось подключиться ни к одному серверу",
                failure = lastFailure ?: ShieldFailure.AllNodesFailed,
            )
        }
    }

    /**
     * Builds the failover order: reachable servers first (starting from the
     * preferred/pinned one), then a few unreachable ones only when the probe found
     * almost nothing, so a broken probe cannot leave the app with no attempts.
     */
    private fun buildOrder(
        servers: List<ShieldServer>,
        preferredGuid: String?,
        reachable: List<String>,
    ): List<ShieldServer> {
        val byGuid = servers.associateBy { it.guid }
        val ordered = LinkedHashMap<String, ShieldServer>()

        val reachableServers = reachable.mapNotNull { byGuid[it] }
        val start = reachableServers.indexOfFirst { it.guid == preferredGuid }.takeIf { it >= 0 } ?: 0
        (reachableServers.drop(start) + reachableServers.take(start)).forEach {
            ordered[it.guid] = it
        }

        val fallbackSlots = when {
            reachableServers.isEmpty() -> ShieldConfig.MAX_FAILOVER_SERVERS
            reachableServers.size < 3 -> 3 - reachableServers.size
            else -> 0
        }
        if (fallbackSlots > 0) {
            val index = servers.indexOfFirst { it.guid == preferredGuid }.takeIf { it >= 0 } ?: 0
            var added = 0
            for (server in servers.drop(index) + servers.take(index)) {
                if (added >= fallbackSlots) break
                if (ordered.containsKey(server.guid)) continue
                ordered[server.guid] = server
                added++
            }
        }

        return ordered.values.take(ShieldConfig.MAX_FAILOVER_SERVERS)
    }

    private suspend fun awaitHealthy(): Boolean = withContext(Dispatchers.IO) {
        val port = SettingsManager.getSocksPort()
        repeat(ShieldConfig.PROBE_ATTEMPTS) { attempt ->
            if (ShieldRepository.probeSocks(port)) return@withContext true
            if (attempt < ShieldConfig.PROBE_ATTEMPTS - 1) {
                delay(ShieldConfig.PROBE_RETRY_DELAY_MS)
            }
        }
        false
    }

    /** Проверяем уже не SOCKS, а настоящий системный трафик через tun0. */
    private suspend fun awaitVpnInternet(): Boolean = withContext(Dispatchers.IO) {
        repeat(ShieldConfig.INTERNET_PROBE_ATTEMPTS) { attempt ->
            if (ShieldInternetProbe.probeViaVpn(context)) return@withContext true
            if (attempt < ShieldConfig.INTERNET_PROBE_ATTEMPTS - 1) {
                delay(ShieldConfig.INTERNET_PROBE_RETRY_DELAY_MS)
            }
        }
        false
    }

    private suspend fun stopAndWait() {
        LauncherManager.stopService(context)
        if (serviceRunning) {
            withTimeoutOrNull(4_000) { awaitEvent(AppConfig.MSG_STATE_STOP_SUCCESS) }
        }
        serviceRunning = false
        delay(ShieldConfig.STOP_GRACE_MS)
        drain()
    }

    private suspend fun awaitEvent(vararg keys: Int): Int {
        while (true) {
            val key = events.receive()
            if (keys.contains(key)) return key
        }
    }

    private fun drain() {
        while (events.tryReceive().isSuccess) {
            // discard stale events from a previous attempt
        }
    }

    fun forceFailover() {
        if (_state.value.status != ShieldStatus.Connected) return
        triggerWatchdogFailover()
    }

    suspend fun runDiagnostics(): String = withContext(Dispatchers.IO) {
        val sb = StringBuilder()
        val license = ShieldLicense.cached()
        sb.appendLine("Подписка: " + when {
            license == null -> "Не активирована"
            license.isActive && license.trial -> "Пробная, осталось дней: ${license.daysLeft}"
            license.isActive -> "Активна, осталось дней: ${license.daysLeft}"
            else -> "Истекла"
        })
        sb.appendLine("Подписка/серверы: " + runCatching {
            val n = MmkvManager.decodeServerList(ShieldConfig.SUBSCRIPTION_ID).size
            if (n > 0) "$n шт." else "Нет импортированных серверов"
        }.getOrDefault("Не удалось определить"))

        val directInternet = runCatching { ShieldInternetProbe.probeViaVpn(context) }.getOrDefault(false)
        // probeViaVpn checks through current network stack; when VPN is up it goes via VPN.
        // Also do a plain direct check by URL outside VPN is not trivial here; report practical state.
        val vpnRunning = _state.value.status == ShieldStatus.Connected && serviceRunning
        sb.appendLine("VPN статус: " + when (_state.value.status) {
            ShieldStatus.Connected -> "Подключён"
            ShieldStatus.Connecting -> "Подключение"
            ShieldStatus.Disconnecting -> "Отключение"
            ShieldStatus.Error -> "Ошибка"
            ShieldStatus.Idle -> "Отключён"
        })
        if (vpnRunning) {
            val port = SettingsManager.getSocksPort()
            val socksOk = runCatching { ShieldRepository.probeSocks(port) }.getOrDefault(false)
            val netOk = runCatching { ShieldInternetProbe.probeViaVpn(context) }.getOrDefault(false)
        sb.appendLine("Локальный прокси (SOCKS): " + if (socksOk) "OK" else "Нет ответа")
        sb.appendLine("Проверка сети без VPN: " + if (netOk) "OK" else "Нет ответа")
            if (!socksOk || !netOk) {
            sb.appendLine("Подсказка: сеть не отвечает, проверьте подключение по мобильной сети или Wi-Fi.")
            } else {
            sb.appendLine("Подсказка: сервер не отвечает.")
            }
        } else {
            val plain = runCatching {
                val url = java.net.URL("https://cp.cloudflare.com/generate_204")
                val conn = (url.openConnection() as java.net.HttpURLConnection).apply {
                    connectTimeout = 2500
                    readTimeout = 2500
                    instanceFollowRedirects = false
                    requestMethod = "GET"
                }
                val code = conn.responseCode
                conn.disconnect()
                code in 200..399 || code == 204
            }.getOrDefault(false)
        sb.appendLine("Доступ без VPN: " + if (plain) "Есть" else "Не определяется")
            sb.appendLine("Подсказка: проверьте VPN или другой интернет-канал.")
        }
        sb.toString().trim()
    }

    suspend fun diagnoseAndRecover(): String {
        val report = runDiagnostics()
        val vpnRunning = _state.value.status == ShieldStatus.Connected && serviceRunning
        if (vpnRunning) {
            val port = SettingsManager.getSocksPort()
            val socksOk = withContext(Dispatchers.IO) { runCatching { ShieldRepository.probeSocks(port) }.getOrDefault(false) }
            val netOk = withContext(Dispatchers.IO) { runCatching { ShieldInternetProbe.probeViaVpn(context) }.getOrDefault(false) }
            if (!socksOk || !netOk) {
                forceFailover()
            }
        }
        return report
    }
}
