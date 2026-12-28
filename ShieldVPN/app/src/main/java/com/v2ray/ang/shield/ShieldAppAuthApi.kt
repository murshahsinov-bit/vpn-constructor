package com.v2ray.ang.shield

import org.json.JSONObject
import java.io.BufferedReader
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import javax.net.ssl.SSLException

object ShieldAppAuthApi {

    data class AppProfile(
        val id: String = "",
        val email: String = "",
        val plan: String = "",
        val planCode: String = "",
        val expiresAt: Long = 0L,
        val daysLeft: Int = 0,
        val active: Boolean = false,
        val sessionToken: String = "",
        val feedUrl: String = "",
    )

    data class ApiResult<T>(
        val ok: Boolean,
        val data: T? = null,
        val error: String? = null,
        val code: Int = 0,
        val raw: JSONObject? = null,
    )

    private fun parseProfile(obj: JSONObject?): AppProfile {
        val u = obj?.optJSONObject("user") ?: obj ?: JSONObject()
        return AppProfile(
            id = u.optString("id", ""),
            email = u.optString("email", ""),
            plan = u.optString("plan", u.optString("plan_code", "")),
            planCode = u.optString("plan_code", u.optString("plan", "")),
            expiresAt = u.optLong("expires_at", 0L),
            daysLeft = u.optInt("days_left", 0),
            active = u.optBoolean("active", false),
            sessionToken = u.optString("session_token", ""),
            feedUrl = u.optString("feed_url", ""),
        )
    }

    private fun readBody(conn: HttpURLConnection): String {
        val stream = runCatching { conn.inputStream }.getOrNull() ?: conn.errorStream
        return stream?.bufferedReader()?.use(BufferedReader::readText).orEmpty()
    }

    private fun isTransportNetworkException(t: Throwable): Boolean {
        return t is SSLException ||
            t is ConnectException ||
            t is SocketTimeoutException ||
            t is UnknownHostException ||
            t is java.io.InterruptedIOException
    }

    private fun postJson(path: String, payload: JSONObject, bearer: String? = null): ApiResult<JSONObject> {
        val bases = ShieldConfig.PANEL_API_BASE_URLS.ifEmpty { listOf(ShieldConfig.PANEL_API_BASE_URL) }
        var lastErr: String? = null
        var lastCode = 0
        for (base in bases) {
            val url = base.trimEnd('/') + path
            try {
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 12000
                    readTimeout = 15000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "TASKO VPN/Android")
                    if (!bearer.isNullOrBlank()) setRequestProperty("Authorization", "Bearer $bearer")
                }
                conn.outputStream.use { os ->
                    os.write(payload.toString().toByteArray(Charsets.UTF_8))
                }
                val code = conn.responseCode
                val body = readBody(conn)
                val json = runCatching { JSONObject(body) }.getOrNull()
                if (code in 200..299 && json?.optBoolean("ok", false) == true) {
                    return ApiResult(ok = true, data = json, code = code, raw = json)
                }
                lastErr = json?.optString("error")?.takeIf { it.isNotBlank() }
                    ?: json?.optString("detail")?.takeIf { it.isNotBlank() }
                    ?: "http_$code"
                lastCode = code
                // Logical 4xx (except transient 408/429): do not failover.
                if (code in 400..499 && code != 408 && code != 429) {
                    return ApiResult(ok = false, error = lastErr, code = code, raw = json)
                }
                // HTTP 5xx: for POST do NOT retry on next domain (avoid duplicate OTP/invoice side effects).
                if (code >= 500) {
                    return ApiResult(ok = false, error = lastErr, code = code, raw = json)
                }
                // Other transient HTTP statuses (408/429) may be retried on next mirror.
            } catch (t: Throwable) {
                lastErr = t.javaClass.simpleName
                // Transport/network exception (request did not reach server): switch to next mirror for all requests.
                if (isTransportNetworkException(t)) {
                    continue
                }
                // Unknown exception: fail closed (do not risk duplicate side effects on POST).
                return ApiResult(ok = false, error = lastErr, code = lastCode)
            }
        }
        return ApiResult(ok = false, error = lastErr ?: "network_error", code = lastCode)
    }

    private fun getJson(path: String, bearer: String? = null): ApiResult<JSONObject> {
        val bases = ShieldConfig.PANEL_API_BASE_URLS.ifEmpty { listOf(ShieldConfig.PANEL_API_BASE_URL) }
        var lastErr: String? = null
        var lastCode = 0
        for (base in bases) {
            val url = base.trimEnd('/') + path
            try {
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 12000
                    readTimeout = 15000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "TASKO VPN/Android")
                    if (!bearer.isNullOrBlank()) setRequestProperty("Authorization", "Bearer $bearer")
                }
                val code = conn.responseCode
                val body = readBody(conn)
                val json = runCatching { JSONObject(body) }.getOrNull()
                if (code in 200..299 && json?.optBoolean("ok", false) == true) {
                    return ApiResult(ok = true, data = json, code = code, raw = json)
                }
                lastErr = json?.optString("error")?.takeIf { it.isNotBlank() } ?: "http_$code"
                lastCode = code
                // Logical 4xx (except transient 408/429): do not failover.
                if (code in 400..499 && code != 408 && code != 429) {
                    return ApiResult(ok = false, error = lastErr, code = code, raw = json)
                }
                // HTTP 5xx: GET is idempotent, safe to retry on next mirror.
                if (code >= 500) {
                    continue
                }
                // Other transient HTTP statuses (408/429) may be retried on next mirror.
            } catch (t: Throwable) {
                lastErr = t.javaClass.simpleName
                // Transport/network exception (request did not reach server): switch to next mirror.
                if (isTransportNetworkException(t)) {
                    continue
                }
                return ApiResult(ok = false, error = lastErr, code = lastCode)
            }
        }
        return ApiResult(ok = false, error = lastErr ?: "network_error", code = lastCode)
    }

    fun sendEmailCode(email: String): ApiResult<JSONObject> {
        return postJson("/api/app/auth/email/send", JSONObject().put("email", email.trim()))
    }

    fun verifyEmailCode(email: String, code: String): ApiResult<AppProfile> {
        val res = postJson("/api/app/auth/email/verify", JSONObject().put("email", email.trim()).put("code", code.trim()))
        return if (res.ok) ApiResult(true, parseProfile(res.data), code = res.code, raw = res.raw) else ApiResult(false, error = res.error, code = res.code, raw = res.raw)
    }

    fun googleSignIn(idToken: String): ApiResult<AppProfile> {
        val res = postJson("/api/app/auth/google", JSONObject().put("id_token", idToken))
        return if (res.ok) ApiResult(true, parseProfile(res.data), code = res.code, raw = res.raw) else ApiResult(false, error = res.error, code = res.code, raw = res.raw)
    }

    fun me(sessionToken: String): ApiResult<AppProfile> {
        val res = getJson("/api/app/me", bearer = sessionToken)
        return if (res.ok) ApiResult(true, parseProfile(res.data), code = res.code, raw = res.raw) else ApiResult(false, error = res.error, code = res.code, raw = res.raw)
    }

    fun createPayment(sessionToken: String, appUserId: String, planId: String, method: String): ApiResult<JSONObject> {
        val payload = JSONObject()
            .put("app_user_id", appUserId)
            .put("plan_id", planId)
            .put("method", method)
        return postJson("/api/pay/create", payload, bearer = sessionToken)
    }
}
