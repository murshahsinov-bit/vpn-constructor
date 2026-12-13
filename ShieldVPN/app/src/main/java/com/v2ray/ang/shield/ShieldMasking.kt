package com.v2ray.ang.shield

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.v2ray.ang.AngApplication
import org.json.JSONObject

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
    val id: String = "",
    val label: String = "",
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
    // Built-in defaults (used offline / before first remote sync). Keep in sync with shared/dpi_presets.json.
    private val DEFAULT_PRESETS = listOf(
        ShieldMaskingPolicy("tlshello-1-3", "TLS Hello 1-3", true, "tlshello", "1-3", "1-2", true, "5-15", "10-20", "chrome"),
        ShieldMaskingPolicy("tlshello-2-5", "TLS Hello 2-5", true, "tlshello", "2-5", "1-2", true, "5-15", "10-20", "chrome"),
        ShieldMaskingPolicy("tlshello-1-1", "TLS Hello 1-1 slow", true, "tlshello", "1-1", "2-5", true, "5-15", "10-20", "chrome"),
        ShieldMaskingPolicy("http-2-5", "HTTP 2-5", true, "http", "2-5", "1-2", true, "5-15", "10-20", "chrome"),
    )

    /** Backward-compatible alias used by older code paths. */
    @JvmStatic
    val ZAPRET_PRESETS: List<ShieldMaskingPolicy>
        get() = presets()

    fun presets(): List<ShieldMaskingPolicy> {
        val cached = ShieldPrefs.dpiPresetsJson() ?: return DEFAULT_PRESETS
        val parsed = parsePresetsJson(cached)
        return if (parsed.isNotEmpty()) parsed else DEFAULT_PRESETS
    }

    fun presetsVersion(): Int {
        val cached = ShieldPrefs.dpiPresetsJson() ?: return 0
        return runCatching { JSONObject(cached).optInt("version", 0) }.getOrDefault(0)
    }

    fun parsePresetsJson(json: String): List<ShieldMaskingPolicy> = runCatching {
        val root = JSONObject(json)
        val arr = root.optJSONArray("presets") ?: return@runCatching emptyList()
        buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val frag = o.optJSONObject("fragment")
                val noise = o.optJSONObject("noise")
                val p = ShieldMaskingPolicy(
                    id = o.optString("id", "preset-$i"),
                    label = o.optString("label", o.optString("id", "preset-$i")),
                    fragmentEnabled = frag?.optBoolean("enabled", true) ?: true,
                    fragmentPackets = frag?.optString("packets", "tlshello")?.ifBlank { "tlshello" } ?: "tlshello",
                    fragmentLength = frag?.optString("length", "2-5")?.ifBlank { "2-5" } ?: "2-5",
                    fragmentInterval = frag?.optString("interval", "1-2")?.ifBlank { "1-2" } ?: "1-2",
                    noiseEnabled = noise?.optBoolean("enabled", true) ?: true,
                    noiseDelay = noise?.optString("delay", "5-15")?.ifBlank { "5-15" } ?: "5-15",
                    noisePacket = noise?.optString("packet", "10-20")?.ifBlank { "10-20" } ?: "10-20",
                    defaultFingerprint = o.optString("defaultFingerprint", "chrome").ifBlank { "chrome" },
                )
                add(p)
            }
        }
    }.getOrDefault(emptyList())

    fun presetByIndex(i: Int): ShieldMaskingPolicy {
        val list = presets()
        return list.getOrElse(i.coerceIn(0, (list.size - 1).coerceAtLeast(0))) { DEFAULT_PRESETS[0] }
    }

    fun presetCount(): Int = presets().size

    /**
     * Resolve policy for current network/mode.
     * If a per-network working preset index is stored, it wins (watchdog-selected).
     */
    fun resolve(mode: ShieldMaskingMode = ShieldPrefs.maskingMode(), presetOverride: Int? = null): ShieldMaskingPolicy {
        val networkKey = ShieldPrefs.networkKey()
        val idx = presetOverride ?: ShieldPrefs.lastZapretPresetIndex(networkKey)
        if (idx >= 0) return presetByIndex(idx)
        val effective = when (mode) {
            ShieldMaskingMode.AUTO -> if (isMobileNetwork()) ShieldMaskingMode.MOBILE_AGGRESSIVE else ShieldMaskingMode.WIFI
            else -> mode
        }
        return when (effective) {
            ShieldMaskingMode.MOBILE_AGGRESSIVE -> ShieldMaskingPolicy(
                id = "mobile-auto",
                label = "Mobile auto",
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
                id = "wifi-auto",
                label = "Wi-Fi auto",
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
