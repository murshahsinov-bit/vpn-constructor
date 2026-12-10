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

    /**
     * Parse GitHub Releases API (/releases/latest) response.
     * Expects an APK asset in the official releases repo and version_code in body
     * (e.g. "version_code: 12") or falls back to parsing tag_name/build metadata.
     */
    fun parseGitHubRelease(payload: String?): AppUpdateInfo? {
        if (payload.isNullOrBlank()) return null
        val root = runCatching { JsonParser.parseString(payload).asJsonObject }.getOrNull() ?: return null
        val tag = runCatching { root.getAsJsonPrimitive("tag_name").asString }.getOrDefault("").trim()
        val body = runCatching { root.getAsJsonPrimitive("body").asString }.getOrDefault("")
        val name = runCatching { root.getAsJsonPrimitive("name").asString }.getOrDefault(tag).ifBlank { tag }

        var code = Regex("""(?im)version[_\s-]*code\s*[:=]\s*(\d+)""").find(body)?.groupValues?.getOrNull(1)?.toIntOrNull() ?: 0
        if (code <= 0) {
            // Fallback: allow tag like v1.2.3+12 or v1.2.3-12
            code = Regex("""[+._-](\d{1,6})$""").find(tag)?.groupValues?.getOrNull(1)?.toIntOrNull() ?: 0
        }

        var apkUrl = ""
        val assets = runCatching { root.getAsJsonArray("assets") }.getOrNull()
        if (assets != null) {
            for (el in assets) {
                val obj = runCatching { el.asJsonObject }.getOrNull() ?: continue
                val url = runCatching { obj.getAsJsonPrimitive("browser_download_url").asString }.getOrDefault("")
                val assetName = runCatching { obj.getAsJsonPrimitive("name").asString }.getOrDefault("")
                if (url.isBlank()) continue
                if (assetName.endsWith(".apk", ignoreCase = true) && isTrustedApkUrl(url)) {
                    apkUrl = url
                    if (code <= 0) {
                        // Try version code from asset name: TaskoVPN_..._vc12.apk or _12.apk
                        code = Regex("""(?:vc|versioncode|build)[-_]?(\d+)""", RegexOption.IGNORE_CASE)
                            .find(assetName)?.groupValues?.getOrNull(1)?.toIntOrNull() ?: code
                    }
                    break
                }
            }
        }
        if (apkUrl.isBlank()) {
            // Fallback to stable release asset URL pattern.
            val fallback = "https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/latest/download/TaskoVPN.apk"
            if (isTrustedApkUrl(fallback)) apkUrl = fallback
        }

        if (code <= 0 || !isTrustedApkUrl(apkUrl)) return null
        val notes = body.lineSequence().firstOrNull { it.isNotBlank() }?.take(280) ?: ""
        val versionName = name.removePrefix("v").ifBlank { tag.removePrefix("v") }
        return AppUpdateInfo(versionName, code, apkUrl, notes)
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
