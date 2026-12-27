package com.v2ray.ang.shield

import android.app.Application
import android.app.DownloadManager
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.util.AppUpdateChecker
import com.v2ray.ang.util.AppUpdateInfo
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * Keeps the controller (and therefore an in-flight failover) alive across
 * configuration changes such as screen rotation.
 */
class ShieldViewModel(application: Application) : AndroidViewModel(application) {

    private val controller = ShieldVpnController(application.applicationContext)

    val state = controller.state

    val telegramPlan = controller.telegramPlan

    private val _update = MutableStateFlow<AppUpdateInfo?>(null)
    val update: StateFlow<AppUpdateInfo?> = _update.asStateFlow()

    private val _updateDownloading = MutableStateFlow(false)
    val updateDownloading: StateFlow<Boolean> = _updateDownloading.asStateFlow()

    private val _updateReadyToInstall = MutableStateFlow(false)
    val updateReadyToInstall: StateFlow<Boolean> = _updateReadyToInstall.asStateFlow()

    init {
        controller.attach()
        refreshUpdateInstallState()
    }

    fun connect(preferredGuid: String?, keepAuto: Boolean = false) =
        controller.connect(preferredGuid, keepAuto)

    fun disconnect() = controller.disconnect()

    fun prefetchSubscription() = controller.ensureSubscription()

    fun ensureLicense() = controller.ensureLicense()

    fun claimTrial() = controller.claimTrial()

    fun activateLicense(raw: String) = controller.activateLicense(raw)

    fun refreshLicense() = controller.refreshLicense()

    fun refreshAppProfile(silent: Boolean = false) = controller.refreshAppProfile(silent)

    fun applyAppProfile(profile: ShieldAppAuthApi.AppProfile) = controller.applyAppProfile(profile)

    fun logoutApp() = controller.logoutApp()

    fun refreshSubscription() = controller.refreshSubscription()

    fun refreshServers() = controller.refreshServers()

    fun pingAll() = controller.pingAll()

    fun openTelegram() = controller.openTelegram()
    fun connectTelegramOnlyForPayment() = controller.connectTelegramOnlyForPayment()

    fun setAutoConnect(enabled: Boolean) = controller.setAutoConnect(enabled)

    fun setAutoMode(enabled: Boolean) = controller.setAutoMode(enabled)

    fun reportPermissionDenied() = controller.reportPermissionDenied()

    suspend fun diagnoseAndRecover(): String = controller.diagnoseAndRecover()

    /** Проверка обновления не блокирует запуск приложения и не трогает сервисы. */
    suspend fun checkForUpdate() {
        val info = ShieldUpdateManager.check() ?: return
        if (AppUpdateChecker.shouldUpdate(BuildConfig.VERSION_CODE, info.versionCode)) {
            _update.value = info
        }
    }

    fun dismissUpdate() {
        _update.value = null
        _updateDownloading.value = false
        _updateReadyToInstall.value = false
    }

    fun startUpdateDownload(info: AppUpdateInfo) {
        val app = getApplication<Application>()
        val id = ShieldApkDownloader.enqueue(app, info)
        if (id == null) return
        _updateDownloading.value = true
        _updateReadyToInstall.value = false
        viewModelScope.launch {
            while (_updateDownloading.value) {
                val status = ShieldApkDownloader.getStatus(app)
                if (status == DownloadManager.STATUS_SUCCESSFUL) {
                    _updateDownloading.value = false
                    _updateReadyToInstall.value = true
                    ShieldApkDownloader.install(app)
                    break
                }
                if (status == DownloadManager.STATUS_FAILED) {
                    _updateDownloading.value = false
                    _updateReadyToInstall.value = false
                    break
                }
                delay(1200)
            }
        }
    }

    fun installDownloadedUpdate() {
        val ok = ShieldApkDownloader.install(getApplication())
        if (ok) _updateReadyToInstall.value = false
    }

    fun refreshUpdateInstallState() {
        val status = ShieldApkDownloader.getStatus(getApplication())
        _updateReadyToInstall.value = status == DownloadManager.STATUS_SUCCESSFUL
        _updateDownloading.value = status == DownloadManager.STATUS_RUNNING || status == DownloadManager.STATUS_PENDING
    }

    override fun onCleared() {
        controller.detach()
        super.onCleared()
    }
}
