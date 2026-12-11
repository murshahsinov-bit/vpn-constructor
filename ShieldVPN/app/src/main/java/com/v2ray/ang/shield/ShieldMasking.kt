package com.v2ray.ang.shield

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.v2ray.ang.AngApplication

enum class ShieldMaskingMode(val key: String) {
    AUTO("auto"),
    WIFI("wifi"),
    MOBILE_AGGRESSIVE("mobile_aggressive");

    companion object {
        fun fromKey(raw: String?): ShieldMaskingMode =
            entries.firstOrNull { it.key.equals(raw?.trim(), ignoreCase = true) } ?: AUTO
    }
}

/** Resolved masking policy used by config builder. */
data class ShieldMaskingPolicy(
    val fragmentEnabled: Boolean,
    val fragmentPackets: String,
    val fragmentLength: String,
    val fragmentInterval: String,
    val noiseEnabled: Boolean,
    val noiseDelay: String,
    val noisePacket: String,
    val defaultFingerprint: String,
)

object ShieldMasking {
    // 4 zapret-inspired presets (try on DPI block)
    val ZAPRET_PRESETS = listOf(
        ShieldMaskingPolicy(true, "tlshello", "1-3", "5-15", true, "5-20", "10-20", "chrome"),
        ShieldMaskingPolicy(true, "tlshello", "5-10", "10-20", true, "5-15", "10-30", "firefox"),
        ShieldMaskingPolicy(true, "tlshello", "10-20", "10-20", true, "10-20", "20-40", "chrome"),
        ShieldMaskingPolicy(true, "tlshello", "20-40", "5-10", false, "10-20", "10-20", "chrome"),
    )

    fun presetByIndex(i: Int): ShieldMaskingPolicy = ZAPRET_PRESETS.getOrElse(i.coerceIn(0, ZAPRET_PRESETS.lastIndex)) { ZAPRET_PRESETS[0] }

    fun resolve(mode: ShieldMaskingMode = ShieldPrefs.maskingMode(), presetOverride: Int? = null): ShieldMaskingPolicy {
        val idx = presetOverride ?: ShieldPrefs.lastZapretPresetIndex(ShieldPrefs.operatorPlmn().ifBlank { "default" })
        if (idx >= 0) return presetByIndex(idx)
        val effective = when (mode) {
            ShieldMaskingMode.AUTO -> if (isMobileNetwork()) ShieldMaskingMode.MOBILE_AGGRESSIVE else ShieldMaskingMode.WIFI
            else -> mode
        }
        return when (effective) {
            ShieldMaskingMode.MOBILE_AGGRESSIVE -> ShieldMaskingPolicy(
                fragmentEnabled = true,
                fragmentPackets = "tlshello",
                fragmentLength = "10-30",
                fragmentInterval = "5-15",
                noiseEnabled = true,
                noiseDelay = "5-20",
                noisePacket = "10-30",
                defaultFingerprint = "chrome",
            )
            ShieldMaskingMode.WIFI, ShieldMaskingMode.AUTO -> ShieldMaskingPolicy(
                fragmentEnabled = true,
                fragmentPackets = "tlshello",
                fragmentLength = "20-50",
                fragmentInterval = "10-30",
                noiseEnabled = false,
                noiseDelay = "10-20",
                noisePacket = "10-20",
                defaultFingerprint = "chrome",
            )
        }
    }

    fun isMobileNetwork(): Boolean = runCatching {
        val app = AngApplication.application
        val cm = app.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
        val network = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(network) ?: return false
        caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) && !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
    }.getOrDefault(false)

    fun modeLabel(mode: ShieldMaskingMode): String = when (mode) {
        ShieldMaskingMode.AUTO -> "Auto"
        ShieldMaskingMode.WIFI -> "Wi-Fi"
        ShieldMaskingMode.MOBILE_AGGRESSIVE -> "Mobile"
    }
}
