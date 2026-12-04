package com.v2ray.ang.util

import com.google.gson.JsonParser

/** Response fields from `/api/version` used by the app update flow. */
data class AppUpdateInfo(
    val versionName: String,
    val versionCode: Int,
    val apkUrl: String,
    val notes: String,
)

/**
 * Pure update-check rules.
 *
 * Network, dialogs and APK download stay in UI layer; this object only decides
 * what is safe and whether an update is newer.
 */
object AppUpdateChecker {
    /**
     * Safe parse of worker response. Invalid JSON or untrusted APK URL returns null.
     */
    fun parse(payload: String?): AppUpdateInfo? {
        if (payload.isNullOrBlank()) return null
        val root = runCatching { JsonParser.parseString(payload).asJsonObject }.getOrNull() ?: return null
        val code = runCatching { root.getAsJsonPrimitive("version_code").asInt }.getOrDefault(0)
        val url = runCatching { root.getAsJsonPrimitive("apk_url").asString }.getOrDefault("")
        if (code <= 0 || !isTrustedApkUrl(url)) return null
        val name = runCatching { root.getAsJsonPrimitive("version_name").asString }.getOrDefault("")
        val notes = runCatching { root.getAsJsonPrimitive("notes").asString }.getOrDefault("")
        return AppUpdateInfo(name, code, url, notes)
    }

    /** Show update only when remote versionCode is actually newer. */
    fun shouldUpdate(currentCode: Int, remoteCode: Int): Boolean =
        remoteCode > 0 && remoteCode > currentCode

    /**
     * APK URL must point to a trusted host. HTTPS required.
     * Trusted: Cloudflare domains and the official APK releases repository.
     */
    fun isTrustedApkUrl(url: String?): Boolean {
        val value = url?.trim().orEmpty()
        if (!value.startsWith("https://", ignoreCase = true)) return false
        val uri = runCatching { java.net.URI(value) }.getOrNull() ?: return false
        val host = uri.host?.lowercase().orEmpty()
        if (host.isBlank()) return false

        val trustedHost = host == "github.com" ||
            host.endsWith(".github.com") ||
            host == "objects.githubusercontent.com" ||
            host.endsWith(".githubusercontent.com") ||
            host.endsWith(".pages.dev") ||
            host.endsWith(".workers.dev")
        if (!trustedHost) return false

        if (host == "github.com" || host.endsWith(".github.com") || host == "objects.githubusercontent.com" || host.endsWith(".githubusercontent.com")) {
            val path = uri.path.orEmpty().lowercase()
            return path.contains("/murshahsinov-bit/tasko-vpn-releases/")
        }
        return true
    }
}
