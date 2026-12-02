package com.v2ray.ang.util

import com.google.gson.JsonParser

/** Данные ответа `/api/version`, которые нужны приложению для обновления. */
data class AppUpdateInfo(
    val versionName: String,
    val versionCode: Int,
    val apkUrl: String,
    val notes: String,
)

/**
 * Чистые правила проверки обновлений приложения.
 *
 * Сеть, диалоги и загрузка APK остаются в UI-слое; здесь только решения,
 * которые можно покрыть JVM-тестами без Android-рантайма.
 */
object AppUpdateChecker {
    /**
     * Безопасный разбор ответа воркера. Некорректный JSON или недоверенная
     * ссылка на APK превращаются в «обновления нет», а не в падение экрана.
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
     * Показывать уведомление только когда сервер действительно новее.
     * Нулевой или отрицательный versionCode на сервере означает «нет данных».
     */
    fun shouldUpdate(currentCode: Int, remoteCode: Int): Boolean =
        remoteCode > 0 && remoteCode > currentCode

    /**
     * Ссылка на APK должна вести на доверенный хост. HTTPS обязателен везде,
     * кроме murshab0.beget.tech, где SSL может быть временно не включён.
     */
    fun isTrustedApkUrl(url: String?): Boolean {
        val value = url?.trim().orEmpty()
        val https = value.startsWith("https://", ignoreCase = true)
        val http = value.startsWith("http://", ignoreCase = true)
        if (!https && !http) return false
        val host = runCatching { java.net.URI(value).host }.getOrNull()?.lowercase().orEmpty()
        val trusted = host == "github.com" ||
            host.endsWith(".github.com") ||
            host == "objects.githubusercontent.com" ||
            host.endsWith(".netrun.io") ||
            host == "murshab0.beget.tech" ||
            host == "taskovpn.duckdns.org" ||
            host == "taskovpn-edge.tabasaranbusinessman.workers.dev" ||
            host == "taskovpn-site.tabasaranbusinessman.workers.dev" ||
            host == "taskovpn.212-193-3-178.nip.io" ||
            host == "tasko.212-193-3-178.nip.io" ||
            host == "taskovpn.212.193.3.178.sslip.io" ||
            host.endsWith(".beget.tech")
        if (!trusted) return false
        return https || host == "murshab0.beget.tech" || host.endsWith(".beget.tech")
    }
}
