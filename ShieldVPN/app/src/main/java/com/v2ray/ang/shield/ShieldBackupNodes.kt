package com.v2ray.ang.shield

/**
 * Deterministic ordering for the public backup mirrors.
 *
 * The generator publishes several shuffled shards so that different devices do
 * not all hammer the same raw URL and do not all import the same first node.
 * The legacy [ShieldConfig.BACKUP_NODES_URL] is always kept as the last resort.
 */
object ShieldBackupNodes {

    internal fun select(candidates: List<String>, deviceId: String): List<String> {
        val normalized = candidates.map { it.trim() }.filter { it.isNotBlank() }.distinct()
        if (normalized.isEmpty()) return emptyList()

        val shards = normalized.filter { isShardUrl(it) }
        val legacy = normalized.filterNot { it in shards }
        if (shards.isEmpty()) return normalized

        val start = stableIndex(deviceId, shards.size)
        return (shards.drop(start) + shards.take(start) + legacy).distinct()
    }

    internal fun isShardUrl(url: String): Boolean =
        url.contains("/nodes_backup_") && url.substringAfterLast("/").endsWith(".txt")

    private fun stableIndex(deviceId: String, size: Int): Int {
        if (size <= 0 || deviceId.isEmpty()) return 0
        var hash = 0
        for (char in deviceId) {
            hash = 31 * hash + char.code
        }
        return (hash and Int.MAX_VALUE) % size
    }
}
