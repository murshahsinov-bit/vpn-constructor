package com.v2ray.ang.shield

import com.v2ray.ang.dto.UrlContentRequest
import com.v2ray.ang.util.AppUpdateChecker
import com.v2ray.ang.util.AppUpdateInfo
import com.v2ray.ang.util.HttpUtil
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Загрузка метаданных обновления с панели. Сеть только здесь и только в IO. */
object ShieldUpdateManager {
    private const val GITHUB_LATEST_RELEASE_API =
        "https://api.github.com/repos/murshahsinov-bit/tasko-vpn-releases/releases/latest"

    suspend fun check(): AppUpdateInfo? = withContext(Dispatchers.IO) {
        val body = runCatching {
            HttpUtil.getUrlContent(
                UrlContentRequest(
                    url = GITHUB_LATEST_RELEASE_API,
                    timeout = 5000,
                    requestHeaders = "Accept: application/vnd.github+json\nUser-Agent: TaskoVPN-Android",
                ),
            )
        }.getOrNull()
        AppUpdateChecker.parseGitHubRelease(body)
    }
}
