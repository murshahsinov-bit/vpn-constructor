package com.v2ray.ang.shield

import android.annotation.SuppressLint
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.util.LogUtil
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

/**
 * Лицензия TASKO VPN: пробный период или оплаченный тариф.
 *
 * Лицензия — подписанный воркером токен `SVS1.<payload>.<signature>`. Клиент не
 * может её продлить: подпись проверяет панель при выдаче подписки. Локально
 * хранится только сам токен и дата окончания, чтобы приложение работало без
 * сети и показывало остаток дней.
 */
data class ShieldLicenseInfo(
    val token: String,
    val plan: String,
    val device: String,
    /** Unix-время окончания, секунды. */
    val expiresAt: Long,
    val trial: Boolean,
) {
    val daysLeft: Int
        get() {
            val seconds = expiresAt - System.currentTimeMillis() / 1000L
            if (seconds <= 0) return 0
            return ((seconds + 86_399) / 86_400).toInt()
        }

    val isActive: Boolean get() = daysLeft > 0

    fun planTitle(): String = when (plan) {
        ShieldLicense.PLAN_TRIAL -> "Пробный период"
        "m1" -> "1 месяц"
        "m3" -> "3 месяца"
        "m12" -> "12 месяцев"
        else -> "Подписка"
    }
}

object ShieldLicense {

    const val PLAN_TRIAL = "trial"

    private const val TAG = "ShieldVPN"
    private const val CONNECT_TIMEOUT_MS = 12_000
    private const val READ_TIMEOUT_MS = 15_000

    /** Повторы на 503: воркер просыпается после первого запроса. */
    private const val RETRY_COUNT = 2
    private const val RETRY_DELAY_MS = 1_500L

    /** Лицензия из хранилища, даже если уже истекла: UI должен показать 0 дней. */
    fun cached(): ShieldLicenseInfo? {
        val token = ShieldPrefs.licenseToken() ?: return null
        val expiresAt = ShieldPrefs.licenseExpiresAt()
        if (expiresAt <= 0L) return null
        return ShieldLicenseInfo(
            token = token,
            plan = ShieldPrefs.licensePlan() ?: "",
            device = ShieldPrefs.licenseDevice() ?: "android",
            expiresAt = expiresAt,
            trial = ShieldPrefs.licenseTrial(),
        )
    }

    fun active(): ShieldLicenseInfo? = cached()?.takeIf { it.isActive }

    /** Стабильный идентификатор установки: переживает pm clear/reinstall. */
    fun deviceId(context: android.content.Context? = null): String {
        val ctx = context ?: runCatching {
            val app = Class.forName("android.app.ActivityThread")
                .getMethod("currentApplication")
                .invoke(null) as? android.content.Context
            app
        }.getOrNull()
        if (ctx != null) {
            val androidId = runCatching {
                android.provider.Settings.Secure.getString(
                    ctx.contentResolver,
                    android.provider.Settings.Secure.ANDROID_ID
                ).orEmpty().trim()
            }.getOrDefault("")
            if (androidId.isNotEmpty() && androidId != "9774d56d682e549c") {
                val digest = java.security.MessageDigest.getInstance("SHA-256")
                    .digest((androidId + "|" + ctx.packageName).toByteArray(Charsets.UTF_8))
                val hex = digest.joinToString("") { "%02x".format(it) }
                val stable = "android-" + hex.take(32)
                if (ShieldPrefs.licenseDeviceId() != stable) {
                    ShieldPrefs.setLicenseDeviceId(stable)
                }
                return stable
            }
        }
        ShieldPrefs.licenseDeviceId()?.let { return it }
        val generated = "android-" + UUID.randomUUID().toString().replace("-", "")
        ShieldPrefs.setLicenseDeviceId(generated)
        return generated
    }

    /**
     * Активирует лицензию по ссылке из бота (`https://…/activate/SVS1…`),
     * deep link (`taskovpn://activate?token=…`, старые `shieldvpn://` тоже работают) или просто по коду.
     */
    fun activate(raw: String): ShieldLicenseInfo {
        val token = extractToken(raw)
        require(token.isNotEmpty()) { "Ссылка активации не распознана. Проверьте ссылку." }
        val body = try {
            post(
                "/api/activate",
                JSONObject()
                    .put("link", raw)
                    .put("device_id", deviceId()),
            )
        } catch (error: IOException) {
            if (error is LicenseServerException) throw error
            LogUtil.w(TAG, "activate network unavailable, using provisional local token")
            JSONObject()
                .put("token", token)
                .put("plan", "pending")
                .put("device", "android")
                .put("expires_at", (System.currentTimeMillis() / 1000L) + 86400L)
                .put("trial", false)
                .put("provisional", true)
        }
        return persist(body)
    }

    /** Пробный период на это устройство. */
    fun requestTrial(): ShieldLicenseInfo {
        val body = post(
            "/api/trial",
            JSONObject()
                .put("device", "android")
                .put("device_id", deviceId()),
        )
        return persist(body)
    }

    /**
     * Перепроверяет лицензию на панели. Null — сеть недоступна (работаем по
     * кэшу). Если панель ответила отказом (например 403 после смены секрета или
     * возврата), бросает [LicenseServerException]: кэш больше не считается
     * доказательством оплаты.
     */
    fun refresh(): ShieldLicenseInfo? {
        val token = ShieldPrefs.licenseToken() ?: return null
        return try {
            persist(get("/api/license?token=${encode(token)}&device_id=${encode(deviceId())}"))
        } catch (error: LicenseServerException) {
            throw error
        } catch (error: IOException) {
            LogUtil.d(TAG, "license refresh failed: ${error.message}")
            null
        }
    }

    fun clear() {
        ShieldPrefs.setLicenseToken(null)
        ShieldPrefs.setLicenseExpiresAt(0L)
        ShieldPrefs.setLicensePlan(null)
        ShieldPrefs.setLicenseDevice(null)
        ShieldPrefs.setLicenseTrial(false)
    }

    // ------------------------------------------------------------------ storage

    private fun persist(body: JSONObject): ShieldLicenseInfo {
        val token = body.optString("token")
            .ifBlank { extractToken(body.optString("subscription_url")) }
            .ifBlank { extractToken(body.optString("ios_url")) }
            .ifBlank { ShieldPrefs.licenseToken().orEmpty() }
        require(token.isNotEmpty()) { "Сервис не вернул лицензию" }

        val expiresAt = body.optLong("expires_at", 0L).takeIf { it > 0L }
            ?: parseDate(body.optString("expires_on"))
            ?: error("Сервис не вернул срок действия")

        val info = ShieldLicenseInfo(
            token = token,
            plan = body.optString("plan"),
            device = body.optString("device").ifBlank { "android" },
            expiresAt = expiresAt,
            trial = body.optBoolean("trial") || body.optString("plan") == PLAN_TRIAL,
        )
        ShieldPrefs.setLicenseToken(info.token)
        ShieldPrefs.setLicenseExpiresAt(info.expiresAt)
        ShieldPrefs.setLicensePlan(info.plan)
        ShieldPrefs.setLicenseDevice(info.device)
        ShieldPrefs.setLicenseTrial(info.trial)
        return info
    }

    /** `2026-12-19` → конец этого дня по UTC, в секундах. */
    @SuppressLint("SimpleDateFormat")
    private fun parseDate(value: String): Long? {
        val clean = value.trim()
        if (clean.length != 10) return null
        return runCatching {
            val date = java.time.LocalDate.parse(clean)
            date.plusDays(1).atStartOfDay(java.time.ZoneOffset.UTC).toEpochSecond() - 1
        }.getOrNull()
    }

    private fun encode(value: String): String =
        java.net.URLEncoder.encode(value, "UTF-8")

    internal fun extractToken(raw: String): String {
        val match = TOKEN_RE.find(raw.trim()) ?: return ""
        return match.value
    }

    private val TOKEN_RE = Regex("SVS1\\.[A-Za-z0-9_-]+\\.[A-Za-z0-9_-]+")

    // ------------------------------------------------------------------ network

    private fun post(path: String, payload: JSONObject): JSONObject =
        request("POST", path, payload.toString())

    private fun get(path: String): JSONObject = request("GET", path, null)

    private fun request(method: String, path: String, body: String?): JSONObject {
        var lastError: IOException? = null
        for (base in ShieldConfig.PANEL_API_BASE_URLS) {
            val url = URL(base + path)
            var attempt = 0
            while (true) {
                try {
                    return performRequest(method, url, body)
                } catch (error: LicenseServerException) {
                    // Transient edge/rate-limit errors: retry once on 503, then fail over to next base.
                    if (error.code == 503 && attempt < RETRY_COUNT) {
                        attempt++
                        Thread.sleep(RETRY_DELAY_MS * attempt)
                        continue
                    }
                    val msg = (error.message ?: "").lowercase()
                    val failover = error.code in setOf(429, 502, 503, 504) || msg.contains("1027")
                    if (failover) {
                        lastError = IOException("panel failover ${error.code}: ${error.message}", error)
                        break
                    }
                    // Auth/business errors should not fail over to another base.
                    throw error
                } catch (error: IOException) {
                    lastError = error
                    break
                }
            }
        }
        throw lastError ?: IOException("panel is unreachable")
    }

    private fun performRequest(method: String, url: URL, body: String?): JSONObject {
        var current = url
        var redirects = 0
        while (true) {
            val connection = (current.openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = CONNECT_TIMEOUT_MS
                readTimeout = READ_TIMEOUT_MS
                instanceFollowRedirects = true
                setRequestProperty("Accept", "application/json")
                setRequestProperty("User-Agent", "ShieldVPN-Android")
                if (body != null) {
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json")
                }
            }
            try {
                if (body != null) {
                    connection.outputStream.use { it.write(body.toByteArray()) }
                }
                val code = connection.responseCode
                if (code in 300..399 && redirects < 3) {
                    val location = connection.getHeaderField("Location")
                    if (!location.isNullOrBlank()) {
                        current = URL(current, location)
                        redirects++
                        continue
                    }
                }
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val json = runCatching { JSONObject(text) }.getOrDefault(JSONObject())
                if (code !in 200..299) {
                    throw LicenseServerException(code, messageFor(code, json))
                }
                return json
            } finally {
                connection.disconnect()
            }
        }
    }

    private fun messageFor(code: Int, json: JSONObject): String = when {
        json.optString("error") == "trial_already_used" -> TRIAL_USED
        code == 409 -> TRIAL_USED
        code == 403 -> "Лицензия недействительна или истекла"
        code == 503 -> "Сервис активации недоступен, попробуйте позже"
        else -> json.optString("message").ifBlank {
            json.optString("error").ifBlank { "Сервис ответил ошибкой $code" }
        }
    }

    const val TRIAL_USED = "Пробный период уже использован на этом устройстве"

    /** Панель отказала в лицензии: кэш надо сбросить и попросить новую ссылку. */
    internal fun isRejected(error: Throwable?): Boolean =
        error is LicenseServerException && error.code == 403

    const val LICENSE_REJECTED = "Лицензия недействительна. Вставьте новую ссылку из бота."

    class LicenseServerException(val code: Int, override val message: String) : IOException(message)
}
