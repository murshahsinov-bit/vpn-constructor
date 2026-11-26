package com.v2ray.ang.shield

import android.app.Application
import androidx.lifecycle.AndroidViewModel

/**
 * Keeps the controller (and therefore an in-flight failover) alive across
 * configuration changes such as screen rotation.
 */
class ShieldViewModel(application: Application) : AndroidViewModel(application) {

    private val controller = ShieldVpnController(application.applicationContext)

    val state = controller.state

    val telegramPlan = controller.telegramPlan

    init {
        controller.attach()
    }

    fun connect(preferredGuid: String?) = controller.connect(preferredGuid)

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

    override fun onCleared() {
        controller.detach()
        super.onCleared()
    }
}
