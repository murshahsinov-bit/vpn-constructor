package com.v2ray.ang.shield

/**
 * Bootstrap bundle mirrors (no open .txt mirrors).
 * jsDelivr is preferred; raw GitHub is a fallback.
 */
object ShieldBackupNodes {

    internal fun select(candidates: List<String>, @Suppress("UNUSED_PARAMETER") deviceId: String): List<String> {
        return candidates.map { it.trim() }.filter { it.isNotBlank() }.distinct()
    }

    internal fun isBundleUrl(url: String): Boolean =
        url.substringBefore('?').substringAfterLast('/').equals("bundle.json", ignoreCase = true)
}
