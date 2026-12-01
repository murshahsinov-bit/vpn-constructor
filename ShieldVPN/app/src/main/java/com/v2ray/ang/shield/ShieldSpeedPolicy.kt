package com.v2ray.ang.shield

import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.util.LogUtil

/**
 * Единый лимит скорости, измеренный по всем серверам локальной подписки.
 *
 * Значения совпадают с netrun_worker/speed_policy.json: средняя пропускная
 * способность 52 серверов (5 MB / 30 s / 5 потоков, xray-knife + Cloudflare).
 * В Xray поле brutal работает только для QUIC/Hysteria2; для VLESS TCP/XHTTP
 * ядро лимитера не имеет. Для них лимит задаётся через policy.levels.0 в
 * CoreConfigManager, а bandwidthDown/Up здесь не выставляются.
 */
object ShieldSpeedPolicy {
    const val DOWNLOAD_MBPS = 20.3972269158421
    const val UPLOAD_MBPS = 20.674745205
    const val DOWNLOAD_BANDWIDTH = "20.397227Mbps"
    const val UPLOAD_BANDWIDTH = "20.674745Mbps"
    const val MEASURED_SERVERS = 52

    private fun isBrutalCapable(item: ProfileItem): Boolean =
        item.configType == com.v2ray.ang.util.AppConfig.EConfigType.HYSTERIA2

    /** Применяет лимит к одному профилю. @return true, если значение изменилось. */
    fun apply(item: ProfileItem): Boolean {
        if (!isBrutalCapable(item)) {
            val changed = !item.bandwidthDown.isNullOrBlank() || !item.bandwidthUp.isNullOrBlank()
            item.bandwidthDown = null
            item.bandwidthUp = null
            return changed
        }
        val changed = item.bandwidthDown != DOWNLOAD_BANDWIDTH || item.bandwidthUp != UPLOAD_BANDWIDTH
        item.bandwidthDown = DOWNLOAD_BANDWIDTH
        item.bandwidthUp = UPLOAD_BANDWIDTH
        return changed
    }

    /** Применяет лимит ко всем профилям подписки TASKO VPN. */
    fun applyToSubscription(): Int {
        val guids = runCatching { MmkvManager.decodeServerList(ShieldConfig.SUBSCRIPTION_ID) }
            .getOrElse { return 0 }
        var updated = 0
        for (guid in guids) {
            val item = runCatching { MmkvManager.decodeServerConfig(guid) }.getOrNull() ?: continue
            if (!apply(item)) continue
            runCatching { MmkvManager.encodeServerConfig(guid, item) }
                .onSuccess { updated++ }
                .onFailure { LogUtil.e("ShieldSpeedPolicy", "cannot save speed policy for $guid", it) }
        }
        return updated
    }
}
