package com.v2ray.ang.shield

import com.v2ray.ang.handler.MmkvManager

/** Small typed wrapper over the shared MMKV settings store. */
object ShieldPrefs {

    fun isBootstrapped(): Boolean =
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_BOOTSTRAPPED, false)

    fun setBootstrapped(value: Boolean) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_BOOTSTRAPPED, value)
    }

    /** Connect as soon as the app is opened. On by default: the app must work out of the box. */
    fun isAutoConnect(): Boolean =
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_AUTO_CONNECT, true)

    fun setAutoConnect(value: Boolean) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_AUTO_CONNECT, value)
    }

    /** True once the first-launch latency race has picked a server. */
    fun isServerRanked(): Boolean =
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_SERVER_RANKED, false)

    fun setServerRanked(value: Boolean) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_SERVER_RANKED, value)
    }

    // ---------------------------------------------------------------- license

    fun licenseToken(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_LICENSE_TOKEN)
            ?.takeIf { it.isNotBlank() }

    fun setLicenseToken(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_TOKEN, value ?: "")
    }

    fun licenseExpiresAt(): Long =
        MmkvManager.decodeSettingsLong(ShieldConfig.PREF_LICENSE_EXPIRES_AT, 0L)

    fun setLicenseExpiresAt(value: Long) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_EXPIRES_AT, value)
    }

    fun licensePlan(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_LICENSE_PLAN)
            ?.takeIf { it.isNotBlank() }

    fun setLicensePlan(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_PLAN, value ?: "")
    }

    fun licenseDevice(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_LICENSE_DEVICE)
            ?.takeIf { it.isNotBlank() }

    fun setLicenseDevice(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_DEVICE, value ?: "")
    }

    fun licenseTrial(): Boolean =
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_LICENSE_TRIAL, false)

    fun setLicenseTrial(value: Boolean) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_TRIAL, value)
    }

    fun licenseDeviceId(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_LICENSE_DEVICE_ID)
            ?.takeIf { it.isNotBlank() }

    fun setLicenseDeviceId(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_LICENSE_DEVICE_ID, value ?: "")
    }

    // ---------------------------------------------------------------- custom media domains

    /** Пользовательские домены для маршрутизации через VPN (без префикса "domain:"). */
    fun mediaProxyDomainsCustom(): List<String> = runCatching {
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_MEDIA_PROXY_DOMAINS_CUSTOM)
            ?.split(",")
            ?.map { it.trim() }
            ?.filter { it.isNotBlank() }
            ?: emptyList()
    }.getOrDefault(emptyList())

    fun setMediaProxyDomainsCustom(domains: List<String>) {
        val clean = domains.mapNotNull(ShieldConfig::normalizeCustomDomain)
            .distinct().sorted().joinToString(",")
        runCatching {
            MmkvManager.encodeSettings(ShieldConfig.PREF_MEDIA_PROXY_DOMAINS_CUSTOM, clean)
        }
    }

    // ---------------------------------------------------------------- operator whitelist

    /** PLMN SIM-карты для выбора операторского белого списка. */
    fun operatorPlmn(): String = runCatching {
        ShieldOperatorDetector.normalizePlmn(
            MmkvManager.decodeSettingsString(ShieldConfig.PREF_OPERATOR_PLMN)
        )
    }.getOrDefault("")

    fun setOperatorPlmn(value: String?) {
        val clean = ShieldOperatorDetector.normalizePlmn(value)
        runCatching {
            MmkvManager.encodeSettings(ShieldConfig.PREF_OPERATOR_PLMN, clean)
        }
    }

    /** Пользователь явно включил операторский белый список; без этого SIM не читаем. */
    fun isOperatorOptIn(): Boolean = runCatching {
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_OPERATOR_OPT_IN, false)
    }.getOrDefault(false)

    fun setOperatorOptIn(enabled: Boolean) {
        runCatching {
            MmkvManager.encodeSettings(ShieldConfig.PREF_OPERATOR_OPT_IN, enabled)
        }
        if (!enabled) setOperatorPlmn(null)
    }

    // ---------------------------------------------------------------- smart RU split

    /** Default ON: common RU/banking apps bypass VPN to avoid blocks/false positives. */
    fun isSmartRuBypassEnabled(): Boolean = runCatching {
        MmkvManager.decodeSettingsBool(ShieldConfig.PREF_SMART_RU_BYPASS, true)
    }.getOrDefault(true)

    fun setSmartRuBypassEnabled(enabled: Boolean) {
        runCatching {
            MmkvManager.encodeSettings(ShieldConfig.PREF_SMART_RU_BYPASS, enabled)
        }
    }

    // ---------------------------------------------------------------- zapret preset rotation (per network)

    fun lastZapretPresetIndex(networkKey: String): Int = runCatching {
        val key = "shield_zapret_preset_idx_${networkKey.ifBlank { "default" }}"
        MmkvManager.decodeSettingsInt(key, -1)
    }.getOrDefault(-1)

    fun setLastZapretPresetIndex(networkKey: String, idx: Int) {
        val key = "shield_zapret_preset_idx_${networkKey.ifBlank { "default" }}"
        runCatching { MmkvManager.encodeSettings(key, idx) }
    }

    fun networkKey(): String = runCatching {
        if (ShieldMasking.isMobileNetwork()) "mobile" else "wifi"
    }.getOrDefault("default")

    // ---------------------------------------------------------------- remote DPI presets (JSON, no APK rebuild)

    fun dpiPresetsVersion(): Int = runCatching {
        MmkvManager.decodeSettingsInt(ShieldConfig.PREF_DPI_PRESETS_VERSION, 0)
    }.getOrDefault(0)

    fun setDpiPresetsVersion(value: Int) {
        runCatching { MmkvManager.encodeSettings(ShieldConfig.PREF_DPI_PRESETS_VERSION, value) }
    }

    fun dpiPresetsJson(): String? = runCatching {
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_DPI_PRESETS_JSON)?.takeIf { it.isNotBlank() }
    }.getOrNull()

    fun setDpiPresetsJson(value: String?) {
        runCatching { MmkvManager.encodeSettings(ShieldConfig.PREF_DPI_PRESETS_JSON, value.orEmpty()) }
    }

    // ---------------------------------------------------------------- RU relay links (snapshot-driven)
    fun getRuRelayLinks(): List<String> = runCatching {
        val raw = MmkvManager.decodeSettingsString("shield_ru_relay_links_json").orEmpty()
        if (raw.isBlank()) return@runCatching emptyList<String>()
        val arr = org.json.JSONArray(raw)
        buildList {
            for (i in 0 until arr.length()) {
                val v = arr.optString(i, "").trim()
                if (v.startsWith("vless://") || v.startsWith("trojan://") || v.startsWith("ss://")) add(v)
            }
        }.distinct().take(10)
    }.getOrDefault(emptyList())

    fun setRuRelayLinks(links: List<String>) {
        runCatching {
            val arr = org.json.JSONArray()
            links.map { it.trim() }
                .filter { it.startsWith("vless://") || it.startsWith("trojan://") || it.startsWith("ss://") }
                .distinct()
                .take(10)
                .forEach { arr.put(it) }
            MmkvManager.encodeSettings("shield_ru_relay_links_json", arr.toString())
        }
    }

    // ---------------------------------------------------------------- masking

    fun maskingMode(): ShieldMaskingMode = runCatching {
        ShieldMaskingMode.fromKey(
            MmkvManager.decodeSettingsString(ShieldConfig.PREF_MASKING_MODE)
        )
    }.getOrDefault(ShieldMaskingMode.AUTO)

    fun setMaskingMode(mode: ShieldMaskingMode) {
        runCatching {
            MmkvManager.encodeSettings(ShieldConfig.PREF_MASKING_MODE, mode.key)
        }
    }

    // ---------------------------------------------------------------- app auth

    fun appSessionToken(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_APP_SESSION_TOKEN)?.takeIf { it.isNotBlank() }

    fun setAppSessionToken(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_SESSION_TOKEN, value ?: "")
    }

    fun appEmail(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_APP_EMAIL)?.takeIf { it.isNotBlank() }

    fun setAppEmail(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_EMAIL, value ?: "")
    }

    fun appUserId(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_APP_USER_ID)?.takeIf { it.isNotBlank() }

    fun setAppUserId(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_USER_ID, value ?: "")
    }

    fun appFeedUrl(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_APP_FEED_URL)?.takeIf { it.isNotBlank() }

    fun setAppFeedUrl(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_FEED_URL, value ?: "")
    }

    fun appPlan(): String? =
        MmkvManager.decodeSettingsString(ShieldConfig.PREF_APP_PLAN)?.takeIf { it.isNotBlank() }

    fun setAppPlan(value: String?) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_PLAN, value ?: "")
    }

    fun appExpiresAt(): Long =
        MmkvManager.decodeSettingsLong(ShieldConfig.PREF_APP_EXPIRES_AT, 0L)

    fun setAppExpiresAt(value: Long) {
        MmkvManager.encodeSettings(ShieldConfig.PREF_APP_EXPIRES_AT, value)
    }

    fun clearAppSession() {
        setAppSessionToken(null)
        setAppEmail(null)
        setAppUserId(null)
        setAppFeedUrl(null)
        setAppPlan(null)
        setAppExpiresAt(0L)
    }
}
