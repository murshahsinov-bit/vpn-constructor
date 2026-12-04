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
        LaunchedEffect(state.initialized, state.license) {
            if (autoConnectAllowed && state.initialized && state.license?.isActive == true) {
                maybeAutoConnect()
            }
        }

        // A device without a licence either gets the free trial here or lands
        // on the activation screen. Only the token from the bot is needed.
        LaunchedEffect(Unit) {
            viewModel.ensureLicense()
        }

        if (state.needsActivation && state.license?.isActive != true) {
            ShieldActivationScreen(
                state = state,
                onActivate = viewModel::activateLicense,
                onTrial = viewModel::claimTrial,
                onBuy = ::openBot,
            )
            return
        }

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
                    // Ручный «спасательный» узел, но без выхода из Auto: следующий
                    // запуск всё равно выберет самый быстрый доступный сервер.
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
            )

            if (showAdInterstitial.value) {
                ShieldAdInterstitial(onFinish = { proceedAfterAd() })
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

internal val ScreenTop = Color(0xFF090D16)
private val ScreenBottom = Color(0xFF0C1322)
internal val CardBg = Color(0xFF111827)
private val CardBorder = Color.White.copy(alpha = 0.08f)
internal val BorderQuiet = Color.White.copy(alpha = 0.08f)
internal val Accent = Color(0xFF10B981)
private val AccentDeep = Color(0xFF042F2E)
private val Neutral = Color(0xFF64748B)
internal val CtaInk = Color(0xFF042F2E)
internal val TextPrimary = Color(0xFFF8FAFC)
internal val TextMuted = Color.White.copy(alpha = 0.6f)
internal val Danger = Color(0xFFF87171)
private val Warning = Color(0xFFF59E0B)

/** Visible reason and the single recovery action for each typed connection error. */
private fun ShieldFailure.messageRes(): Int = when (this) {
    ShieldFailure.NoLicense -> R.string.shield_error_no_license
    ShieldFailure.Subscription -> R.string.shield_error_subscription
    ShieldFailure.NoServers -> R.string.shield_error_no_servers
    ShieldFailure.Permission -> R.string.shield_error_permission
    ShieldFailure.AllNodesFailed -> R.string.shield_error_all_nodes
}

private fun ShieldFailure.actionRes(): Int = when (this) {
    ShieldFailure.NoLicense -> R.string.shield_error_open_bot
    else -> R.string.shield_error_retry
}

/** How long the Telegram action waits for the tunnel before opening the app anyway. */
private const val TELEGRAM_CONNECT_WAIT_MS = 18_000L

/** Lucide icons are shipped as Android vector drawables (module-qualified R). */
private object ShieldIcons {
    val Settings = com.composables.icons.lucide.R.drawable.lucide_ic_settings
    val Chevron = com.composables.icons.lucide.R.drawable.lucide_ic_chevron_right
    val Globe = com.composables.icons.lucide.R.drawable.lucide_ic_globe
    val Send = com.composables.icons.lucide.R.drawable.lucide_ic_send
    val Key = com.composables.icons.lucide.R.drawable.lucide_ic_key_round
    val Zap = com.composables.icons.lucide.R.drawable.lucide_ic_zap
    val External = com.composables.icons.lucide.R.drawable.lucide_ic_external_link
}

// ------------------------------------------------------------ licence gate

@Composable
private fun licenseLabel(info: ShieldLicenseInfo?): String = when {
    info == null -> stringResource(R.string.shield_license_checking)
    !info.isActive -> stringResource(R.string.shield_license_expired)
    info.trial -> stringResource(R.string.shield_license_trial, info.daysLeft)
    else -> stringResource(R.string.shield_license_paid, info.daysLeft)
}

/**
 * The first screen a device sees: there is no account to sign in to. Paste the
 * activation link from the bot, retry the trial, or open the bot to get a link.
 */
@Composable
private fun ShieldActivationScreen(
    state: ShieldUiState,
    onActivate: (String) -> Unit,
    onTrial: () -> Unit,
    onBuy: () -> Unit,
) {
    var link by rememberSaveable { mutableStateOf("") }

    Box(
        Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(ScreenTop, ScreenBottom))),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .navigationBarsPadding()
                .padding(horizontal = 16.dp, vertical = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                ShieldMark(modifier = Modifier.size(36.dp), fill = Accent, check = ScreenTop)
                Spacer(Modifier.width(8.dp))
                Text(
                    text = stringResource(R.string.app_name),
                    color = TextPrimary,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                )
            }

            Spacer(Modifier.height(40.dp))

            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                color = CardBg,
                border = BorderStroke(1.dp, BorderQuiet),
            ) {
                Column(Modifier.padding(20.dp)) {
                    Text(
                        text = stringResource(R.string.shield_license_title),
                        color = TextPrimary,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = stringResource(R.string.shield_license_explain),
                        color = TextMuted,
                        fontSize = 13.sp,
                        lineHeight = 20.sp,
                        modifier = Modifier.padding(top = 8.dp),
                    )

                    AnimatedVisibility(
                        visible = state.licenseMessage != null,
                        enter = fadeIn() + slideInVertically { it / 3 },
                        exit = fadeOut() + slideOutVertically { it / 3 },
                    ) {
                        state.licenseMessage?.let { message ->
                            Text(
                                text = message,
                                color = Warning,
                                fontSize = 13.sp,
                                modifier = Modifier.padding(top = 16.dp),
                            )
                        }
                    }

                    Spacer(Modifier.height(20.dp))

                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        color = CardBg,
                        border = BorderStroke(1.dp, BorderQuiet),
                    ) {
                        TextField(
                            value = link,
                            onValueChange = { link = it },
                            placeholder = {
                                Text(
                                    text = stringResource(R.string.shield_license_hint),
                                    color = TextMuted,
                                    fontSize = 14.sp,
                                )
                            },
                            colors = TextFieldDefaults.colors(
                                focusedTextColor = TextPrimary,
                                unfocusedTextColor = TextPrimary,
                                focusedPlaceholderColor = TextMuted,
                                unfocusedPlaceholderColor = TextMuted,
                                focusedContainerColor = Color.Transparent,
                                unfocusedContainerColor = Color.Transparent,
                                focusedIndicatorColor = Color.Transparent,
                                unfocusedIndicatorColor = Color.Transparent,
                                cursorColor = Accent,
                            ),
                            singleLine = true,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(52.dp),
                        )
                    }

                    Spacer(Modifier.height(12.dp))

                    Button(
                        onClick = { onActivate(link) },
                        enabled = !state.licenseBusy && link.isNotBlank(),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Accent,
                            contentColor = CtaInk,
                            disabledContainerColor = Accent.copy(alpha = 0.35f),
                            disabledContentColor = CtaInk.copy(alpha = 0.6f),
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 52.dp),
                    ) {
                        Icon(
                            painter = painterResource(ShieldIcons.Key),
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = if (state.licenseBusy) {
                                stringResource(R.string.shield_license_activating)
                            } else {
                                stringResource(R.string.shield_license_activate)
                            },
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
            }

            Spacer(Modifier.height(12.dp))

            OutlinedButton(
                onClick = onTrial,
                enabled = !state.licenseBusy,
                border = BorderStroke(1.dp, Accent.copy(alpha = 0.45f)),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp),
            ) {
                Icon(
                    painter = painterResource(ShieldIcons.Zap),
                    contentDescription = null,
                    tint = Accent,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    text = stringResource(R.string.shield_license_try_free),
                    color = TextPrimary,
                    fontWeight = FontWeight.Medium,
                )
            }

            Spacer(Modifier.height(12.dp))

            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(role = Role.Button, onClick = onBuy)
                    .semantics(mergeDescendants = true) { role = Role.Button },
                shape = RoundedCornerShape(16.dp),
                color = CardBg,
                border = BorderStroke(1.dp, BorderQuiet),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        painter = painterResource(ShieldIcons.External),
                        contentDescription = null,
                        tint = TextMuted,
                        modifier = Modifier.size(18.dp),
                    )
                    Spacer(Modifier.width(12.dp))
                    Text(
                        text = stringResource(R.string.shield_license_buy),
                        color = TextPrimary,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier.weight(1f),
                    )
                    Icon(
                        painter = painterResource(ShieldIcons.Chevron),
                        contentDescription = null,
                        tint = TextMuted,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
        }
    }
}

// ----------------------------------------------------------------- main screen

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ShieldScreen(
    state: ShieldUiState,
    update: AppUpdateInfo?,
    updateDownloading: Boolean,
    updateReadyToInstall: Boolean,
    onToggle: () -> Unit,
    onOpenSettings: () -> Unit,
    onRetry: () -> Unit,
    onOpenBot: () -> Unit,
    onSelectAuto: () -> Unit,
    onSelectCountry: (ShieldCountry) -> Unit,
    onSelectServer: (String) -> Unit,
    onTelegram: () -> Unit,
    onDismissUpdate: () -> Unit,
    onDownloadUpdate: (AppUpdateInfo) -> Unit,
    onRunDiagnostics: suspend () -> String,
    onBatteryOptimization: () -> Unit,
) {
    var showCountryPicker by rememberSaveable { mutableStateOf(false) }
    var showServerPicker by rememberSaveable { mutableStateOf(false) }
    var showAi by rememberSaveable { mutableStateOf(false) }
    var showDiagnostics by rememberSaveable { mutableStateOf(false) }
    var diagnosticsText by remember { mutableStateOf("") }
    var diagnosticsBusy by remember { mutableStateOf(false) }
    val diagnosticsScope = rememberCoroutineScope()

    val accent = when (state.status) {
        ShieldStatus.Connected -> Accent
        ShieldStatus.Error -> Danger
        ShieldStatus.Connecting, ShieldStatus.Disconnecting -> Warning
        ShieldStatus.Idle -> Accent
    }
    val accentDark = when (state.status) {
        ShieldStatus.Connected -> AccentDeep
        ShieldStatus.Error -> Color(0xFF7F1D1D)
        ShieldStatus.Connecting, ShieldStatus.Disconnecting -> Color(0xFF8A5A0B)
        ShieldStatus.Idle -> Color(0xFF14432F)
    }

    // Три чистых состояния: ожидание, соединение, защищённое подключение.
    val buttonLabel = stringResource(
        when (state.status) {
            ShieldStatus.Connected -> R.string.shield_button_connected
            ShieldStatus.Connecting, ShieldStatus.Disconnecting -> R.string.shield_status_connecting
            else -> R.string.shield_connect
        }
    )

    val countryPickerLabel = stringResource(R.string.shield_select_country)
    val telegramTroubleTitle = stringResource(R.string.shield_telegram_trouble_title)

    // Выбор лучшего узла остаётся внутри контроллера; пользователю виден только Auto.
    val selectedServer = state.servers.firstOrNull { it.guid == state.selectedGuid }
    val connected = state.status == ShieldStatus.Connected
    val countryTitle = selectedServer?.country.orEmpty()
    val autoTitle = if (connected && countryTitle.isNotBlank()) {
        "${selectedServer?.flag.orEmpty()} $countryTitle".trim()
    } else {
        stringResource(R.string.shield_auto_card_idle)
    }
    val activePing = state.pings[state.selectedGuid]
        ?.takeIf { it != Long.MAX_VALUE }
        ?: state.autoPingMs
    val selectedCountryKey = selectedServer?.let { "${it.flag}|${it.country}" }

    Box(
        Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(ScreenTop, ScreenBottom))),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .navigationBarsPadding()
                .padding(horizontal = 16.dp, vertical = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = stringResource(R.string.app_name),
                        color = TextPrimary,
                        fontSize = 20.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Surface(
                        modifier = Modifier.padding(top = 8.dp),
                        shape = RoundedCornerShape(999.dp),
                        color = CardBg,
                        border = BorderStroke(1.dp, BorderQuiet),
                    ) {
                        Text(
                            text = licenseLabel(state.license),
                            color = if (state.license?.isActive == true) Accent else Warning,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Medium,
                            style = TextStyle(fontFeatureSettings = "tnum"),
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        )
                    }
                }
                IconButton(onClick = onOpenSettings) {
                    Icon(
                        painter = painterResource(ShieldIcons.Settings),
                        contentDescription = stringResource(R.string.shield_open_settings),
                        tint = TextMuted,
                        modifier = Modifier.size(22.dp),
                    )
                }
            }

            Spacer(Modifier.weight(1f))

            ConnectButton(
                label = buttonLabel,
                accent = accent,
                accentDark = accentDark,
                pulsing = state.status == ShieldStatus.Connecting,
                connected = state.status == ShieldStatus.Connected,
                enabled = state.status != ShieldStatus.Disconnecting,
                onClick = onToggle,
            )

            val failure = state.failure.takeIf { state.status == ShieldStatus.Error }
            if (failure != null) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = CardBg,
                    border = BorderStroke(1.dp, Danger.copy(alpha = 0.3f)),
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = stringResource(failure.messageRes()),
                            color = TextPrimary,
                            fontSize = 13.sp,
                            modifier = Modifier.weight(1f),
                        )
                        Spacer(Modifier.width(8.dp))
                        TextButton(
                            onClick = if (failure == ShieldFailure.NoLicense) onOpenBot else onRetry,
                        ) {
                            Text(
                                text = stringResource(failure.actionRes()),
                                color = Danger,
                                fontSize = 13.sp,
                            )
                        }
                    }
                }
                Spacer(Modifier.height(12.dp))
            } else {
                Spacer(Modifier.height(16.dp))
            }

            // Обычные попытки подключения остаются невидимыми: только ошибка даёт действие.

            Spacer(Modifier.height(24.dp))

            // Auto остаётся одной карточкой; внутри — только страны и пинг лучшего узла.

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = CardBg,
                border = BorderStroke(1.dp, BorderQuiet),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(role = Role.Button, onClick = { showCountryPicker = true })
                    .semantics { contentDescription = countryPickerLabel },
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = if (connected && countryTitle.isNotBlank()) selectedServer?.flag.orEmpty() else "🌐",
                        fontSize = 20.sp,
                        modifier = Modifier.padding(end = 12.dp),
                    )
                    Text(
                        text = autoTitle,
                        color = TextPrimary,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (connected) {
                        Spacer(Modifier.width(8.dp))
                        PingLabel(pingMs = activePing, pinging = false)
                    }
                    Text(
                        text = "›",
                        color = TextMuted,
                        fontSize = 20.sp,
                        modifier = Modifier.padding(start = 8.dp),
                    )
                }
            }

            Spacer(Modifier.weight(1f))

            // Нижняя карточка: Telegram-прокси как запасной путь, без ручных настроек.
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = CardBg,
                    border = BorderStroke(1.dp, BorderQuiet),
                    modifier = Modifier
                        .weight(1f)
                        .clickable(role = Role.Button) { showAi = true },
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text("??-????????", color = TextPrimary, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                        Text("?????? ?? ???????????", color = TextMuted, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
                    }
                }
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = CardBg,
                    border = BorderStroke(1.dp, BorderQuiet),
                    modifier = Modifier
                        .weight(1f)
                        .clickable(role = Role.Button) {
                            showDiagnostics = true
                            diagnosticsBusy = true
                            diagnosticsText = "???????? ???????????..."
                            diagnosticsScope.launch {
                                diagnosticsText = runCatching { onRunDiagnostics() }.getOrElse { "?? ??????? ????????? ???????????." }
                                diagnosticsBusy = false
                            }
                        },
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text("???????????", color = TextPrimary, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                        Text("????????? ???????????", color = TextMuted, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
                    }
                }
            }

            Spacer(Modifier.height(12.dp))

            Surface(
                shape = RoundedCornerShape(16.dp),
                color = CardBg,
                border = BorderStroke(1.dp, BorderQuiet),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(role = Role.Button, onClick = onBatteryOptimization),
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("??????????? ???????", color = TextPrimary, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                        Text("????????? ???????????, ????? VPN ?????? ?????????? ??????????", color = TextMuted, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
                    }
                    Text("???????", color = Accent, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                }
            }

            Spacer(Modifier.height(12.dp))

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = CardBg,
                border = BorderStroke(1.dp, BorderQuiet),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(role = Role.Button, onClick = onTelegram)
                    .semantics { contentDescription = telegramTroubleTitle },
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        painter = painterResource(ShieldIcons.Send),
                        contentDescription = null,
                        tint = Accent,
                        modifier = Modifier.size(22.dp),
                    )
                    Spacer(Modifier.width(12.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = stringResource(R.string.shield_telegram_trouble_title),
                            color = TextPrimary,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Medium,
                        )
                        Text(
                            text = stringResource(R.string.shield_telegram_trouble_subtitle),
                            color = TextMuted,
                            fontSize = 13.sp,
                            modifier = Modifier.padding(top = 4.dp),
                        )
                    }
                }
            }
        }

        if (showCountryPicker) {
            CountryPickerSheet(
                countries = state.countries.filterNot { it.isRussian() },
                autoSelected = state.autoMode,
                selectedCountryKey = selectedServer?.let { "${it.flag}|${it.country}" },
                autoPingMs = state.autoPingMs,
                onDismiss = { showCountryPicker = false },
                onSelectAuto = {
                    showCountryPicker = false
                    onSelectAuto()
                },
                onSelectCountry = { country ->
                    showCountryPicker = false
                    onSelectCountry(country)
                },
                onOpenServerPicker = {
                    showCountryPicker = false
                    showServerPicker = true
                },
            )
        }

        if (showServerPicker) {
            ServerPickerSheet(
                servers = state.servers,
                countries = state.countries,
                countryServers = state.countryServers,
                pings = state.pings,
                autoPingMs = state.autoPingMs,
                selectedGuid = state.selectedGuid,
                autoMode = state.autoMode,
                pinging = state.pinging,
                onDismiss = { showServerPicker = false },
                onSelectAuto = {
                    showServerPicker = false
                    onSelectAuto()
                },
                onSelect = { guid ->
                    showServerPicker = false
                    onSelectServer(guid)
                },
                onTelegram = onTelegram,
            )
        }

        if (showAi) {
            ShieldAiSupportSheet(onDismiss = { showAi = false })
        }

        if (showDiagnostics) {
            AlertDialog(
                onDismissRequest = { if (!diagnosticsBusy) showDiagnostics = false },
                containerColor = CardBg,
                title = { Text("??????????? ???????????", color = TextPrimary, fontSize = 20.sp, fontWeight = FontWeight.SemiBold) },
                text = {
                    Column {
                        if (diagnosticsBusy) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                CircularProgressIndicator(modifier = Modifier.size(18.dp), color = Accent, strokeWidth = 2.dp)
                                Spacer(Modifier.width(10.dp))
                                Text("????????...", color = TextMuted, fontSize = 13.sp)
                            }
                            Spacer(Modifier.height(10.dp))
                        }
                        Text(diagnosticsText, color = TextMuted, fontSize = 13.sp)
                    }
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            diagnosticsBusy = true
                            diagnosticsText = "???????? ???????????..."
                            diagnosticsScope.launch {
                                diagnosticsText = runCatching { onRunDiagnostics() }.getOrElse { "?? ??????? ????????? ???????????." }
                                diagnosticsBusy = false
                            }
                        },
                        enabled = !diagnosticsBusy,
                    ) { Text("????????? ?????", color = Accent) }
                },
                dismissButton = {
                    TextButton(onClick = { if (!diagnosticsBusy) showDiagnostics = false }) {
                        Text("???????", color = TextMuted)
                    }
                },
            )
        }
    }

    update?.let { info ->
        UpdateDialog(
            info = info,
            downloading = updateDownloading,
            readyToInstall = updateReadyToInstall,
            onDismiss = onDismissUpdate,
            onDownload = { onDownloadUpdate(info) },
        )
    }
}

@Composable
private fun UpdateDialog(
    info: AppUpdateInfo,
    downloading: Boolean,
    readyToInstall: Boolean,
    onDismiss: () -> Unit,
    onDownload: () -> Unit,
) {
    val buttonText = when {
        readyToInstall -> "Установить"
        downloading -> "Загрузка..."
        else -> stringResource(R.string.shield_update_download)
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = CardBg,
        title = {
            Text(
                text = stringResource(R.string.shield_update_title),
                color = TextPrimary,
                fontSize = 20.sp,
                fontWeight = FontWeight.SemiBold,
            )
        },
        text = {
            Text(
                text = if (downloading) "Загружается ${info.versionName}… После загрузки откроется установщик."
                       else stringResource(R.string.shield_update_message, info.versionName),
                color = TextMuted,
                fontSize = 13.sp,
            )
        },
        confirmButton = {
            Button(
                onClick = onDownload,
                enabled = !downloading,
                colors = ButtonDefaults.buttonColors(
                    containerColor = Accent,
                    contentColor = AccentDeep,
                ),
            ) {
                Text(buttonText)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(
                    text = stringResource(R.string.shield_update_later),
                    color = TextMuted,
                )
            }
        },
    )
}

// ---------------------------------------------------------------------- widgets

@Composable
private fun ConnectButton(
    label: String,
    accent: Color,
    accentDark: Color,
    pulsing: Boolean,
    connected: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    val haptic = LocalHapticFeedback.current
    val transition = rememberInfiniteTransition(label = "connect")
    val pulse by transition.animateFloat(
        initialValue = 0.12f,
        targetValue = 0.42f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1_400),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulse",
    )
    val glow = if (pulsing) pulse else if (connected) 0.20f else 0.12f
    val scaleTarget = if (pulsing) 1f + pulse * 0.04f else 1f
    val scale by animateFloatAsState(
        targetValue = scaleTarget,
        animationSpec = spring(dampingRatio = 0.65f, stiffness = 240f),
        label = "connectScale",
    )
    val ringColor by animateColorAsState(
        targetValue = if (connected) accent.copy(alpha = 0.85f) else Color.White.copy(alpha = 0.20f),
        animationSpec = tween(durationMillis = 300),
        label = "connectRing",
    )

    Box(
        modifier = Modifier
            .size(208.dp)
            .scale(scale)
            .clip(CircleShape)
            .background(
                Brush.radialGradient(
                    listOf(accent.copy(alpha = glow), Color.Transparent),
                ),
            )
            .clickable(
                enabled = enabled,
                role = Role.Button,
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                    onClick()
                },
            )
            .semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        // Hairline concentric ring around the disc.
        Box(
            modifier = Modifier
                .size(180.dp)
                .border(width = 1.dp, color = ringColor, shape = CircleShape),
        )
        Box(
            modifier = Modifier
                .size(148.dp)
                .clip(CircleShape)
                .background(
                    Brush.radialGradient(
                        listOf(accent.copy(alpha = 0.96f), accent, accentDark),
                    ),
                ),
            contentAlignment = Alignment.Center,
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                ShieldMark(
                    modifier = Modifier.size(48.dp),
                    fill = Color.White,
                    check = accentDark,
                )
                Spacer(Modifier.height(4.dp))
                Text(
                    text = label,
                    color = CtaInk,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }
}

@Composable
private fun ShieldMark(modifier: Modifier, fill: Color, check: Color) {
    Canvas(modifier = modifier) {
        val w = size.width
        val h = size.height
        val shield = Path().apply {
            moveTo(w * 0.5f, h * 0.05f)
            lineTo(w * 0.9f, h * 0.22f)
            lineTo(w * 0.9f, h * 0.5f)
            cubicTo(w * 0.9f, h * 0.76f, w * 0.73f, h * 0.9f, w * 0.5f, h * 0.97f)
            cubicTo(w * 0.27f, h * 0.9f, w * 0.1f, h * 0.76f, w * 0.1f, h * 0.5f)
            lineTo(w * 0.1f, h * 0.22f)
            close()
        }
        drawPath(shield, color = fill)

        val strokeWidth = w * 0.1f
        drawLine(
            color = check,
            start = Offset(w * 0.32f, h * 0.5f),
            end = Offset(w * 0.45f, h * 0.64f),
            strokeWidth = strokeWidth,
            cap = StrokeCap.Round,
        )
        drawLine(
            color = check,
            start = Offset(w * 0.45f, h * 0.64f),
            end = Offset(w * 0.7f, h * 0.37f),
            strokeWidth = strokeWidth,
            cap = StrokeCap.Round,
        )
    }
}

@Composable
private fun ServerCard(
    autoMode: Boolean,
    flag: String,
    title: String,
    tag: String,
    pingMs: Long?,
    pinging: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(role = Role.Button, onClick = onClick)
            .semantics(mergeDescendants = true) { role = Role.Button },
        shape = RoundedCornerShape(16.dp),
        color = CardBg,
        border = BorderStroke(1.dp, BorderQuiet),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(text = flag, fontSize = 22.sp)
            Spacer(Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = if (autoMode) {
                        stringResource(R.string.shield_mode_auto)
                    } else {
                        stringResource(R.string.shield_mode_manual)
                    },
                    color = Accent,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    text = title,
                    color = TextPrimary,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (tag.isNotBlank()) {
                    Text(
                        text = tag,
                        color = TextMuted,
                        fontSize = 11.sp,
                    )
                }
            }
            PingLabel(pingMs = pingMs, pinging = pinging)
            Spacer(Modifier.width(8.dp))
            Icon(
                painter = painterResource(ShieldIcons.Chevron),
                contentDescription = null,
                tint = TextMuted,
                modifier = Modifier.size(18.dp),
            )
        }
    }
}

@Composable
private fun PingLabel(pingMs: Long?, pinging: Boolean) {
    if (pinging && pingMs == null) {
        CircularProgressIndicator(
            modifier = Modifier.size(14.dp),
            color = Warning,
            strokeWidth = 2.dp,
        )
        return
    }
    val text = when {
        pingMs == null -> stringResource(R.string.shield_ping_unknown)
        pingMs == Long.MAX_VALUE -> stringResource(R.string.shield_ping_offline)
        else -> stringResource(R.string.shield_ping_value, pingMs)
    }
    val color = pingColor(pingMs)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(color),
        )
        Spacer(Modifier.width(6.dp))
        Text(
            text = text,
            color = color,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            style = TextStyle(fontFeatureSettings = "tnum"),
        )
    }
}

private fun pingColor(pingMs: Long?): Color = when {
    pingMs == null -> TextMuted
    pingMs == Long.MAX_VALUE -> Danger
    pingMs < 180 -> Accent
    pingMs < 450 -> Warning
    else -> Danger
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalFoundationApi::class)
@Composable
private fun ServerPickerSheet(
    servers: List<ShieldServer>,
    countries: List<ShieldCountry>,
    countryServers: Map<String, List<ShieldServer>>,
    pings: Map<String, Long>,
    autoPingMs: Long?,
    selectedGuid: String?,
    autoMode: Boolean,
    pinging: Boolean,
    onDismiss: () -> Unit,
    onSelectAuto: () -> Unit,
    onSelect: (String) -> Unit,
    onTelegram: () -> Unit,
) {
    val haptic = LocalHapticFeedback.current
    val resources = LocalContext.current.resources
    var showAll by rememberSaveable { mutableStateOf(false) }
    var openCountryKey by rememberSaveable { mutableStateOf<String?>(null) }
    var details by remember { mutableStateOf<ShieldServer?>(null) }
    val nodes = openCountryKey?.let(countryServers::get).orEmpty()
    val selectedKey = servers.firstOrNull { it.guid == selectedGuid }
        ?.let { "${it.flag}|${it.country}" }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = CardBg,
    ) {
        Column(Modifier.padding(horizontal = 16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = stringResource(R.string.shield_servers_title),
                    color = TextPrimary,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f),
                )
                if (pinging) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        color = Accent,
                        strokeWidth = 2.dp,
                    )
                }
            }
            Text(
                text = stringResource(R.string.shield_server_details_hint),
                color = TextMuted,
                fontSize = 11.sp,
                modifier = Modifier.padding(top = 4.dp, bottom = 8.dp),
            )
        }

        LazyColumn(
            modifier = Modifier
                .heightIn(max = 480.dp)
                .padding(bottom = 24.dp),
        ) {
            if (openCountryKey == null) {
                item(key = "auto") {
                    ServerRow(
                        icon = ShieldIcons.Zap,
                        title = stringResource(R.string.shield_auto_best),
                        subtitle = stringResource(R.string.shield_auto_mode_hint),
                        pingMs = autoPingMs,
                        selected = autoMode,
                        onClick = onSelectAuto,
                    )
                }
            }
            if (openCountryKey != null) {
                item(key = "back") {
                    TextButton(
                        onClick = { openCountryKey = null },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 4.dp),
                    ) {
                        Text(
                            text = stringResource(R.string.shield_back_to_countries),
                            color = Accent,
                            fontSize = 13.sp,
                        )
                    }
                }
            }
            if (openCountryKey != null) {
                items(nodes.size, key = { nodes[it].guid }) { idx ->
                    val server = nodes[idx]
                    ServerRow(
                        icon = null,
                        flag = server.flag,
                        title = "${server.country.ifBlank { "Узел" }} #${idx + 1}",
                        subtitle = "",
                        pingMs = pings[server.guid],
                        selected = !autoMode && server.guid == selectedGuid,
                        onClick = { onSelect(server.guid) },
                        onLongClick = {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            details = server
                        },
                    )
                }
            } else if (showAll) {
                items(servers.size, key = { servers[it].guid }) { idx ->
                    val server = servers[idx]
                    val cleanTitle = server.country.ifBlank { "Узел" }
                    val sameCountryIdx = servers.take(idx + 1).count { it.country == server.country && it.country.isNotBlank() }
                    ServerRow(
                        icon = null,
                        flag = server.flag,
                        title = if (server.country.isNotBlank()) "$cleanTitle #$sameCountryIdx" else cleanTitle,
                        subtitle = "",
                        pingMs = pings[server.guid],
                        selected = !autoMode && server.guid == selectedGuid,
                        onClick = { onSelect(server.guid) },
                        onLongClick = {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            details = server
                        },
                    )
                }
            } else {
                items(countries, key = { it.key }) { country ->
                    ServerRow(
                        icon = null,
                        flag = country.flag,
                        title = country.name,
                        subtitle = if (country.bestPingMs == Long.MAX_VALUE) {
                            resources.getQuantityString(
                                R.plurals.shield_country_servers_unknown,
                                country.serverCount,
                                country.serverCount,
                            )
                        } else {
                            resources.getQuantityString(
                                R.plurals.shield_country_servers,
                                country.serverCount,
                                country.serverCount,
                                country.bestPingMs,
                            )
                        },
                        pingMs = country.bestPingMs.takeIf { it != Long.MAX_VALUE },
                        selected = !autoMode && country.key == selectedKey,
                        onClick = { openCountryKey = country.key },
                    )
                }
            }
            if (openCountryKey == null) {
                item(key = "toggle") {
                    TextButton(
                        onClick = { showAll = !showAll },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 4.dp),
                    ) {
                        Text(
                            text = stringResource(
                                if (showAll) R.string.shield_show_countries
                                else R.string.shield_show_all_servers,
                            ),
                            color = Accent,
                            fontSize = 13.sp,
                        )
                    }
                }
                item(key = "telegram") {
                    ServerRow(
                        icon = ShieldIcons.Send,
                        title = stringResource(R.string.shield_telegram),
                        subtitle = stringResource(R.string.shield_telegram_hint),
                        pingMs = null,
                        selected = false,
                        onClick = onTelegram,
                    )
                }
            }
        }
    }

    details?.let { server ->
        AlertDialog(
            onDismissRequest = { details = null },
            title = {
                Text(
                    text = stringResource(R.string.shield_server_details),
                    color = TextPrimary,
                )
            },
            text = {
                Column {
                    Text(
                        text = server.title,
                        color = TextPrimary,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(12.dp))
                    Text(
                        text = stringResource(
                            R.string.shield_server_address,
                            server.address.ifBlank { "—" },
                        ),
                        color = TextMuted,
                        fontSize = 13.sp,
                    )
                    Text(
                        text = stringResource(
                            R.string.shield_server_port,
                            server.port.ifBlank { "—" },
                        ),
                        color = TextMuted,
                        fontSize = 13.sp,
                    )
                    Text(
                        text = stringResource(
                            R.string.shield_server_sni,
                            server.sni.ifBlank { "—" },
                        ),
                        color = TextMuted,
                        fontSize = 13.sp,
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = { details = null }) {
                    Text(text = stringResource(R.string.shield_close), color = Accent)
                }
            },
            containerColor = CardBg,
            titleContentColor = TextPrimary,
            textContentColor = TextMuted,
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ServerRow(
    icon: Int? = null,
    flag: String = "",
    title: String,
    subtitle: String,
    pingMs: Long?,
    selected: Boolean,
    onClick: () -> Unit,
    onLongClick: (() -> Unit)? = null,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .combinedClickable(
                enabled = true,
                role = Role.Button,
                onClick = onClick,
                onLongClick = onLongClick,
            )
            .semantics(mergeDescendants = true) { role = Role.Button }
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(
                painter = painterResource(icon),
                contentDescription = null,
                tint = Accent,
                modifier = Modifier.size(22.dp),
            )
        } else if (flag.isNotBlank()) {
            Text(text = flag, fontSize = 22.sp)
        }
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                color = TextPrimary,
                fontSize = 15.sp,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = subtitle,
                color = TextMuted,
                fontSize = 11.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(Modifier.width(12.dp))
        PingLabel(pingMs = pingMs, pinging = false)
        if (selected) {
            Spacer(Modifier.width(8.dp))
            Box(
                modifier = Modifier
                    .size(8.dp)
                    .clip(CircleShape)
                    .background(Accent),
            )
        }
    }
}

/**
 * Country-only picker. Every row represents the fastest node of that country;
 * individual servers and their counts stay inside the controller.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CountryPickerSheet(
    countries: List<ShieldCountry>,
    autoSelected: Boolean,
    selectedCountryKey: String?,
    autoPingMs: Long?,
    onDismiss: () -> Unit,
    onSelectAuto: () -> Unit,
    onSelectCountry: (ShieldCountry) -> Unit,
    onOpenServerPicker: () -> Unit,
) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = CardBg,
    ) {
        Column(Modifier.padding(horizontal = 16.dp)) {
            Text(
                text = stringResource(R.string.shield_auto_picker_title),
                color = TextPrimary,
                fontSize = 18.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.padding(bottom = 8.dp),
            )
        }
        LazyColumn(
            modifier = Modifier
                .heightIn(max = 480.dp)
                .padding(bottom = 24.dp),
        ) {
            item(key = "auto") {
                CountryRow(
                    flag = "⚡",
                    title = stringResource(R.string.shield_auto_picker_title),
                    pingMs = autoPingMs,
                    selected = autoSelected,
                    onClick = onSelectAuto,
                )
            }
            items(countries, key = { it.key }) { country ->
                CountryRow(
                    flag = country.flag,
                    title = country.name,
                    pingMs = country.bestPingMs.takeIf { it != Long.MAX_VALUE },
                    selected = !autoSelected && country.key == selectedCountryKey,
                    onClick = { onSelectCountry(country) },
                )
            }
            item(key = "manual_node") {
                CountryRow(
                    flag = "⋮",
                    title = stringResource(R.string.shield_other_node),
                    pingMs = null,
                    selected = false,
                    onClick = onOpenServerPicker,
                )
            }
        }
    }
}

@Composable
private fun CountryRow(
    flag: String,
    title: String,
    pingMs: Long?,
    selected: Boolean,
    onClick: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(role = Role.Button, onClick = onClick)
            .semantics(mergeDescendants = true) { role = Role.Button }
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = flag, fontSize = 22.sp)
        Spacer(Modifier.width(12.dp))
        Text(
            text = title,
            color = TextPrimary,
            fontSize = 15.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        Spacer(Modifier.width(12.dp))
        PingLabel(pingMs = pingMs, pinging = false)
        if (selected) {
            Spacer(Modifier.width(8.dp))
            Box(
                modifier = Modifier
                    .size(8.dp)
                    .clip(CircleShape)
                    .background(Accent),
            )
        }
    }
}


@Composable
private fun ShieldAdInterstitial(
    onFinish: () -> Unit,
) {
    var secondsLeft by remember { mutableIntStateOf(ShieldAdGate.COUNTDOWN_SEC) }
    var finished by remember { mutableStateOf(false) }
    val done = {
        if (!finished) {
            finished = true
            onFinish()
        }
    }

    LaunchedEffect(Unit) {
        var left = ShieldAdGate.COUNTDOWN_SEC
        while (left > 0) {
            delay(1000)
            left -= 1
            secondsLeft = left
        }
        done()
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xF2090D16))
            .clickable(enabled = false) {},
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 24.dp, vertical = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Спонсорская пауза",
                    color = TextMuted,
                    fontSize = 13.sp,
                )
                TextButton(onClick = { done() }) {
                    Text(
                        text = if (secondsLeft > 0) "Закрыть · ${secondsLeft}с" else "Закрыть",
                        color = TextPrimary,
                        fontSize = 13.sp,
                    )
                }
            }

            Spacer(Modifier.weight(1f))

            Box(
                modifier = Modifier
                    .size(96.dp)
                    .clip(RoundedCornerShape(28.dp))
                    .background(CardBg)
                    .border(BorderStroke(1.dp, CardBorder), RoundedCornerShape(28.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    painter = painterResource(ShieldIcons.Zap),
                    contentDescription = null,
                    tint = Accent,
                    modifier = Modifier.size(44.dp),
                )
            }

            Spacer(Modifier.height(20.dp))

            Text(
                text = "TASKO VPN",
                color = TextPrimary,
                fontSize = 24.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Spacer(Modifier.height(8.dp))
            Text(
                text = "Пробный доступ поддерживается спонсорским показом.\nПодключение начнётся автоматически.",
                color = TextMuted,
                fontSize = 14.sp,
                lineHeight = 20.sp,
                textAlign = TextAlign.Center,
            )

            Spacer(Modifier.height(28.dp))

            // Ad SDK placement slot (Appodeal / Start.io / other crypto-friendly SDK).
            // Keep this container for SDK-rendered creative; no IP/SZ required.
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(220.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .background(Color(0xFF111827))
                    .border(BorderStroke(1.dp, CardBorder), RoundedCornerShape(18.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = "Реклама",
                        color = TextMuted,
                        fontSize = 12.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = "Место для рекламного блока",
                        color = TextPrimary.copy(alpha = 0.72f),
                        fontSize = 14.sp,
                    )
                }
            }

            Spacer(Modifier.weight(1f))

            Text(
                text = "Подключение начнётся через ${secondsLeft} сек.",
                color = Accent,
                fontSize = 13.sp,
            )
            Spacer(Modifier.height(8.dp))
        }
    }
}
