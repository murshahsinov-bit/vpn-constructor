package com.v2ray.ang.shield

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.v2ray.ang.util.LogUtil
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/**
 * Проверяет реальный интернет через поднятый VPN-интерфейс, а не только через
 * локальный SOCKS-inbound Xray. tun0 может подняться, но не маршрутизировать
 * трафик (битый default route, DNS, MTU после handover) — такой узел нельзя
 * показывать пользователю как «Подключено».
 */
object ShieldInternetProbe {

    /** Чистое решение для JVM-тестов: 204 и любые другие 2xx считаются успехом. */
    fun isSuccessful(responseCode: Int?): Boolean = responseCode != null && responseCode in 200..299

    private val endpoints = listOf(
        URL("https://cp.cloudflare.com/generate_204"),
        URL("https://captive.apple.com/hotspot-detect.html"),
        URL("http://${ShieldConfig.HEALTH_HOST}${ShieldConfig.HEALTH_PATH}"),
    )

    suspend fun probeViaVpn(context: Context): Boolean = withContext(Dispatchers.IO) {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            ?: return@withContext false

        // activeNetwork на Android 15 может остаться Wi-Fi/LTE даже после
        // поднятия tun0 — поэтому смотрим все сети и убеждаемся, что VPN есть.
        // Привязывать сокет к VPN-сети нельзя: ядро отдаёт EPERM для чужих
        // сетей, поэтому сам запрос идёт обычным маршрутом процесса, который
        // уже идёт через tun0.
        val hasVpn = manager.allNetworks.any { network ->
            manager.getNetworkCapabilities(network)
                ?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true
        }
        if (!hasVpn) {
            LogUtil.w("ShieldVPN", "VPN internet probe: no VPN network found")
            return@withContext false
        }

        repeat(ShieldConfig.INTERNET_PROBE_ATTEMPTS) { attempt ->
            for (endpoint in endpoints) {
                var connection: HttpURLConnection? = null
                try {
                    connection = endpoint.openConnection() as? HttpURLConnection ?: continue
                    connection?.apply {
                        connectTimeout = ShieldConfig.INTERNET_PROBE_TIMEOUT_MS.toInt()
                        readTimeout = ShieldConfig.INTERNET_PROBE_TIMEOUT_MS.toInt()
                        instanceFollowRedirects = false
                        requestMethod = "GET"
                    }
                    val code = connection?.responseCode
                    if (isSuccessful(code)) return@withContext true
                    LogUtil.w("ShieldVPN", "VPN internet probe: HTTP response $code from $endpoint")
                } catch (t: Throwable) {
                    LogUtil.w("ShieldVPN", "VPN internet probe failed: ${t.message}")
                } finally {
                    connection?.disconnect()
                }
            }
            if (attempt < ShieldConfig.INTERNET_PROBE_ATTEMPTS - 1) {
                delay(ShieldConfig.INTERNET_PROBE_RETRY_DELAY_MS)
            }
        }
        false
    }
}
