package com.v2ray.ang.shield

import com.v2ray.ang.dto.UrlContentRequest
import com.v2ray.ang.util.AppUpdateChecker
import com.v2ray.ang.util.AppUpdateInfo
import com.v2ray.ang.util.HttpUtil
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Загрузка метаданных обновления с панели. Сеть только здесь и только в IO. */
object ShieldUpdateManager {
    suspend fun check(): AppUpdateInfo? = withContext(Dispatchers.IO) {
        for (base in ShieldConfig.PANEL_API_BASE_URLS) {
            val url = "${base.trimEnd('/')}/api/version"
            val body = runCatching {
                HttpUtil.getUrlContent(UrlContentRequest(url = url, timeout = 5000))
            }.getOrNull()
            val info = AppUpdateChecker.parse(body)
            if (info != null) return@withContext info
        }
        null
    }
}
