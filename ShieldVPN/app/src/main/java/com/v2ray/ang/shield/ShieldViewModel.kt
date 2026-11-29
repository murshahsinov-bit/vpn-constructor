package com.v2ray.ang.shield

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.util.AppUpdateChecker
import com.v2ray.ang.util.AppUpdateInfo
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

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

    init {
        controller.attach()
    }

    fun connect(preferredGuid: String?, keepAuto: Boolean = false) =
        controller.connect(preferredGuid, keepAuto)

    fun disconnect() = controller.disconnect()

    fun prefetchSubscription() = controller.ensureSubscription()

    fun ensureLicense() = controller.ensureLicense()

    fun claimTrial() = controller.claimTrial()

    fun activateLicense(raw: String) = controller.activateLicense(raw)

    fun refreshLicense() = controller.refreshLicense()

    fun refreshSubscription() = controller.refreshSubscription()

    fun refreshServers() = controller.refreshServers()

    fun pingAll() = controller.pingAll()

    fun openTelegram() = controller.openTelegram()

    fun setAutoConnect(enabled: Boolean) = controller.setAutoConnect(enabled)

    fun setAutoMode(enabled: Boolean) = controller.setAutoMode(enabled)

    fun reportPermissionDenied() = controller.reportPermissionDenied()

    /** Проверка обновления не блокирует запуск приложения и не трогает сервисы. */
    suspend fun checkForUpdate() {
        val info = ShieldUpdateManager.check() ?: return
        if (AppUpdateChecker.shouldUpdate(BuildConfig.VERSION_CODE, info.versionCode)) {
            _update.value = info
        }
    }

    fun dismissUpdate() {
        _update.value = null
    }

    override fun onCleared() {
        controller.detach()
        super.onCleared()
    }
}
