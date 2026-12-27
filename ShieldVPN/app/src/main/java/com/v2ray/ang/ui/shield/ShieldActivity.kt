package com.v2ray.ang.ui.shield

import android.content.Intent
import android.net.Uri
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.Toast
import com.v2ray.ang.shield.ShieldAdGate
import androidx.activity.compose.BackHandler
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.rememberDrawerState
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.NavigationDrawerItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.v2ray.ang.R
import com.v2ray.ang.enums.PermissionType
import com.v2ray.ang.handler.SettingsManager
import com.v2ray.ang.shield.ShieldConfig
import com.v2ray.ang.shield.ShieldCountry
import com.v2ray.ang.shield.isRussian
import com.v2ray.ang.shield.ShieldFailure
import com.v2ray.ang.shield.ShieldLicenseInfo
import com.v2ray.ang.shield.ShieldPrefs
import com.v2ray.ang.shield.ShieldServer
import com.v2ray.ang.shield.ShieldStatus
import com.v2ray.ang.shield.ShieldTelegram
import com.v2ray.ang.shield.ShieldTelegramPlan
import com.v2ray.ang.shield.ShieldUiState
import com.v2ray.ang.shield.ShieldViewModel
import com.v2ray.ang.ui.base.HelperBaseComponentActivity
import com.v2ray.ang.util.AppUpdateInfo
import com.v2ray.ang.ui.settings.SettingsActivity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * The only user-facing screen of TASKO VPN.
 *
 * Flow: activation link -> one layered connect button -> server picker ("Авто" by
 * default). There is no e-mail/account gate: a licence token from the bot is the
 * only credential. Technical controls live in Settings; the picker shows only
 * clean country names, a neutral transport tag and the measured latency.
 */
class ShieldActivity : HelperBaseComponentActivity() {

    private val viewModel: ShieldViewModel by viewModels()

    private var pendingGuid: String? = null
    private var adPendingGuid: String? = null
    private var autoConnectHandled = false
    private var autoConnectAllowed = true
    private val showAdInterstitial = androidx.compose.runtime.mutableStateOf(false)

    private val vpnPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            if (result.resultCode == RESULT_OK) {
                startConnect(pendingGuid)
            } else {
                viewModel.reportPermissionDenied()
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Only auto-connect on a cold start, not after a rotation.
        autoConnectAllowed = savedInstanceState == null
        checkAndRequestPermission(PermissionType.POST_NOTIFICATIONS) {}
        // READ_PHONE_STATE запрашивается только из настроек после явного opt-in.
        handleActivationIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleActivationIntent(intent)
    }

    /**
     * `taskovpn://activate?token=SVS1…` from the sales bot or the activation
     * page. Old `shieldvpn://` links are still accepted. Applied immediately:
     * the licence screen is already on top.
     */
    private fun handleActivationIntent(intent: Intent?) {
        val data = intent?.data ?: return
        val scheme = data.scheme.orEmpty()
        if (scheme != ShieldConfig.ACTIVATION_SCHEME &&
            scheme != ShieldConfig.LEGACY_ACTIVATION_SCHEME
        ) return
        if (data.host != ShieldConfig.ACTIVATION_HOST) return
        val token = data.getQueryParameter("token").orEmpty()
        if (token.isBlank()) return
        viewModel.activateLicense(token)
    }

    @Composable
    override fun ScreenContent() {
        val state by viewModel.state.collectAsStateWithLifecycle()
        val update by viewModel.update.collectAsStateWithLifecycle()
        val updateDownloading by viewModel.updateDownloading.collectAsStateWithLifecycle()
        val updateReadyToInstall by viewModel.updateReadyToInstall.collectAsStateWithLifecycle()

        LaunchedEffect(Unit) {
            viewModel.telegramPlan.collect { plan -> handleTelegramPlan(plan) }
        }

        // OTA: фоновая проверка не мешает запуску и не трогает VPN-сервисы.
        LaunchedEffect(Unit) {
            viewModel.checkForUpdate()
        }

        BackHandler { moveTaskToBack(false) }

        // Connect as soon as the licence gate is passed and the daemon has
        // reported whether a tunnel is already up.
        LaunchedEffect(state.initialized, state.license, state.appSessionActive) {
            if (autoConnectAllowed && state.initialized && (state.license?.isActive == true || state.appSessionActive)) {
                maybeAutoConnect()
            }
        }

        // A device without a licence either gets the free trial here or lands
        // on the activation screen. Only the token from the bot is needed.
        LaunchedEffect(Unit) {
            viewModel.ensureLicense()
        }

        var showLegacyActivation by remember { mutableStateOf(false) }
        if (state.needsActivation && state.license?.isActive != true && !state.appSessionActive) {
            if (showLegacyActivation) {
                ShieldActivationScreen(
                    state = state,
                    onActivate = viewModel::activateLicense,
                    onTrial = viewModel::claimTrial,
                    onBuy = ::openBot,
                    onTelegramOnlyPayment = {
                        viewModel.connectTelegramOnlyForPayment()
                        openBot()
                    },
                )
            } else {
                ShieldAuthScreen(
                    busy = state.appBusy || state.licenseBusy,
                    message = state.appMessage ?: state.licenseMessage,
                    onClose = { showLegacyActivation = true },
                    onAuthed = { profile -> viewModel.applyAppProfile(profile) },
                )
            }
            return
        }

        var showAccount by remember { mutableStateOf(false) }
        var showPremium by remember { mutableStateOf(false) }
        var showAuth by remember { mutableStateOf(false) }
        val drawerState = rememberDrawerState(initialValue = DrawerValue.Closed)
        val scope = rememberCoroutineScope()

        ModalNavigationDrawer(
            drawerState = drawerState,
            drawerContent = {
                ModalDrawerSheet(drawerContainerColor = CardBg) {
                    Spacer(Modifier.height(16.dp))
                    Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp)) {
                        Text(if (state.appSessionActive) (state.appEmail ?: "Аккаунт") else "Войти", color = TextPrimary, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.height(4.dp))
                        Text(if (state.appSessionActive) "ID: ${state.appUserId ?: "—"}" else "Синхронизация подписки и оплаты", color = TextMuted, fontSize = 13.sp)
                    }
                    Spacer(Modifier.height(8.dp))
                    NavigationDrawerItem(label = { Text("Мой аккаунт") }, selected = false, onClick = { scope.launch { drawerState.close() }; if (state.appSessionActive) showAccount = true else showAuth = true }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Выбрать сервер") }, selected = false, onClick = { scope.launch { drawerState.close() } }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Умный прокси") }, selected = false, onClick = { scope.launch { drawerState.close() }; startActivity(Intent(this@ShieldActivity, SettingsActivity::class.java)) }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Поделиться приложением") }, selected = false, onClick = {
                        scope.launch { drawerState.close() }
                        val share = Intent(Intent.ACTION_SEND).apply { type = "text/plain"; putExtra(Intent.EXTRA_TEXT, "TASKO VPN — https://t.me/taskovpnbot") }
                        startActivity(Intent.createChooser(share, "Поделиться"))
                    }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Вопросы и ответы") }, selected = false, onClick = { scope.launch { drawerState.close() }; openBot() }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Настройки") }, selected = false, onClick = { scope.launch { drawerState.close() }; startActivity(Intent(this@ShieldActivity, SettingsActivity::class.java)) }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    NavigationDrawerItem(label = { Text("Поддержка @shakhsinovvv") }, selected = false, onClick = { scope.launch { drawerState.close() }; runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://t.me/shakhsinovvv"))) } }, colors = NavigationDrawerItemDefaults.colors(unselectedTextColor = TextPrimary))
                    Spacer(Modifier.weight(1f))
                    Box(Modifier.padding(16.dp).fillMaxWidth().background(Brush.horizontalGradient(listOf(AccentBlue.copy(alpha=0.35f), Accent.copy(alpha=0.25f))), RoundedCornerShape(16.dp)).clickable { scope.launch { drawerState.close() }; showPremium = true }.padding(16.dp)) {
                        Text("Попробуйте Премиум без рекламы", color = TextPrimary, fontWeight = FontWeight.Medium)
                    }
                }
            }
        ) {
            Box(Modifier.fillMaxSize()) {
                ShieldScreen(
                    state = state,
                    update = update,
                    updateDownloading = updateDownloading,
                    updateReadyToInstall = updateReadyToInstall,
                    onToggle = {
                        when (state.status) {
                            ShieldStatus.Connected, ShieldStatus.Connecting -> viewModel.disconnect()
                            else -> requestConnect(null, gateAd = true)
                        }
                    },
                    onOpenSettings = {
                        startActivity(Intent(this@ShieldActivity, SettingsActivity::class.java))
                    },
                    onRetry = { requestConnect(null, gateAd = true) },
                    onOpenBot = ::openBot,
                    onSelectAuto = {
                        viewModel.setAutoMode(true)
                        requestConnect(null, gateAd = true)
                    },
                    onSelectCountry = { country ->
                        if (country.bestGuid.isNotBlank()) viewModel.connect(country.bestGuid)
                    },
                    onSelectServer = { guid ->
                        viewModel.connect(guid, keepAuto = true)
                    },
                    onTelegram = viewModel::openTelegram,
                    onDismissUpdate = viewModel::dismissUpdate,
                    onDownloadUpdate = { info ->
                        if (viewModel.updateReadyToInstall.value) viewModel.installDownloadedUpdate()
                        else viewModel.startUpdateDownload(info)
                    },
                    onRunDiagnostics = { viewModel.diagnoseAndRecover() },
                    onBatteryOptimization = { openBatteryOptimizationSettings() },
                    onOpenAccount = { if (state.appSessionActive) showAccount = true else showAuth = true },
                    onOpenMenu = { scope.launch { drawerState.open() } },
                )

                if (showAuth) {
                    Box(Modifier.fillMaxSize()) {
                        ShieldAuthScreen(
                            busy = state.appBusy || state.licenseBusy,
                            message = state.appMessage ?: state.licenseMessage,
                            onClose = { showAuth = false },
                            onAuthed = { profile -> viewModel.applyAppProfile(profile); showAuth = false; showAccount = true },
                        )
                    }
                }
                if (showAccount) {
                    Surface(Modifier.fillMaxSize(), color = ScreenTop) {
                        ShieldAccountScreen(
                            email = state.appEmail ?: ShieldPrefs.appEmail(),
                            userId = state.appUserId ?: ShieldPrefs.appUserId(),
                            plan = state.appPlan ?: ShieldPrefs.appPlan(),
                            expiresAt = if (state.appExpiresAt > 0) state.appExpiresAt else ShieldPrefs.appExpiresAt(),
                            active = state.appSessionActive || (ShieldPrefs.appExpiresAt() > System.currentTimeMillis() / 1000L),
                            onBack = { showAccount = false },
                            onOpenPremium = { showPremium = true },
                            onLogout = { viewModel.logoutApp(); showAccount = false },
                            onSupport = { runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://t.me/shakhsinovvv"))) } },
                        )
                    }
                }
                if (showPremium) {
                    Surface(Modifier.fillMaxSize(), color = ScreenTop) {
                        ShieldPremiumScreen(
                            appUserId = state.appUserId ?: ShieldPrefs.appUserId(),
                            onBack = { showPremium = false },
                            onPaymentSuccess = { viewModel.refreshAppProfile(); viewModel.refreshSubscription() },
                        )
                    }
                }

                if (showAdInterstitial.value) {
                    ShieldAdInterstitial(onFinish = { proceedAfterAd() })
                }
            }
        }
    }

    private fun openBatteryOptimizationSettings() {
        try {
            val pm = getSystemService(PowerManager::class.java)
            val pkg = packageName
            val ignoring = pm?.isIgnoringBatteryOptimizations(pkg) == true
            val intent = if (!ignoring) {
                Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$pkg")
                }
            } else {
                Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
            }
            startActivity(intent)
        } catch (_: Exception) {
            runCatching {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            }
        }
    }

    private fun openUpdate(info: AppUpdateInfo) {
        if (viewModel.updateReadyToInstall.value) {
            viewModel.installDownloadedUpdate()
        } else {
            viewModel.startUpdateDownload(info)
        }
    }

    // ------------------------------------------------------------------ VPN start

    private fun maybeAutoConnect() {
        if (autoConnectHandled) return
        autoConnectHandled = true
        lifecycleScope.launch {
            val autoConnect = withContext(Dispatchers.IO) { ShieldPrefs.isAutoConnect() }
            if (!autoConnect) return@launch

            val ready = withTimeoutOrNull(2_500) { viewModel.state.first { it.initialized } }
                ?: viewModel.state.value
            if (ready.status == ShieldStatus.Connected || ready.status == ShieldStatus.Connecting) {
                return@launch
            }
            requestConnect(null)
        }
    }

    private fun requestConnect(preferredGuid: String?, gateAd: Boolean = false) {
        val isTrial = viewModel.state.value.license?.trial == true
        if (gateAd && ShieldAdGate.shouldShow(isTrial = isTrial)) {
            adPendingGuid = preferredGuid
            showAdInterstitial.value = true
            return
        }
        pendingGuid = preferredGuid
        val consent = if (SettingsManager.isVpnMode()) VpnService.prepare(this) else null
        if (consent != null) {
            vpnPermissionLauncher.launch(consent)
            return
        }
        startConnect(preferredGuid)
    }

    private fun proceedAfterAd() {
        ShieldAdGate.markShown()
        showAdInterstitial.value = false
        val guid = adPendingGuid
        adPendingGuid = null
        requestConnect(guid, gateAd = false)
    }

    private fun startConnect(preferredGuid: String?) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.CINNAMON_BUN) {
            checkAndRequestPermission(PermissionType.ACCESS_LOCAL_NETWORK) {
                viewModel.connect(preferredGuid)
            }
            return
        }
        viewModel.connect(preferredGuid)
    }

    // ----------------------------------------------------------- Bot / activation

    /** Opens the sales bot: trial, plans and Stars payments live there. */
    private fun openBot() {
        runCatching {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(ShieldConfig.BOT_URL)))
        }
    }

    // ----------------------------------------------------------------- Telegram

    /**
     * Telegram launch policy: use the MTProto proxy from the combiner whenever
     * one answers; the VPN tunnel is only a fallback when every proxy is down.
     * The user never types proxy settings into Telegram.
     */
    private fun handleTelegramPlan(plan: ShieldTelegramPlan) {
        when (plan) {
            is ShieldTelegramPlan.NotInstalled -> {
                toast(R.string.shield_telegram_missing)
                runCatching { startActivity(ShieldTelegram.storeIntent()) }
            }

            is ShieldTelegramPlan.UseProxy -> {
                toast(R.string.shield_telegram_proxy)
                launchTelegram(ShieldTelegram.proxyIntent(this, plan.proxy))
            }

            is ShieldTelegramPlan.VpnReady -> launchTelegram()

            is ShieldTelegramPlan.NeedsVpn -> {
                toast(R.string.shield_telegram_connecting)
                requestConnect(null)
                lifecycleScope.launch {
                    withTimeoutOrNull(TELEGRAM_CONNECT_WAIT_MS) {
                        viewModel.state.first {
                            it.status == ShieldStatus.Connected || it.status == ShieldStatus.Error
                        }
                    }
                    launchTelegram()
                }
            }
        }
    }

    private fun launchTelegram(proxyIntent: Intent? = null) {
        val intent = proxyIntent ?: ShieldTelegram.launchIntent(this)
        if (intent == null) {
            toast(R.string.shield_telegram_missing)
            runCatching { startActivity(ShieldTelegram.storeIntent()) }
            return
        }
        runCatching { startActivity(intent) }
    }

    private fun toast(id: Int) {
        Toast.makeText(this, getString(id), Toast.LENGTH_SHORT).show()
    }
}

// ---------------------------------------------------------------------- design

internal val ScreenTop = Color(0xFF131221)
internal val ScreenBottom = Color(0xFF1B1A2E)
internal val CardBg = Color(0xFF222038)
internal val CardBorder = Color.White.copy(alpha = 0.10f)
internal val BorderQuiet = Color.White.copy(alpha = 0.10f)
internal val Accent = Color(0xFF00E5A8)
internal val AccentBlue = Color(0xFF2563EB)
internal val AccentPurple = Color(0xFF7C5CFF)
internal val AccentDeep = Color(0xFF0B2A3A)
internal val Neutral = Color(0xFF8A90A8)
internal val CtaInk = Color(0xFF04131A)
internal val TextPrimary = Color(0xFFF6F7FB)
internal val TextMuted = Color.White.copy(alpha = 0.64f)
internal val Danger = Color(0xFFF87171)
internal val Warning = Color(0xFFF59E0B)

/** Visible reason and the single recovery action for each typed connection error. */
