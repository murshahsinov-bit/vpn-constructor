package com.v2ray.ang.shield

import com.v2ray.ang.util.LogUtil
import java.net.URI
import java.net.URLDecoder

/**
 * Safe parser/normalizer for branded TASKO share links.
 *
 * Supports:
 * - tasko://<standard-share-link>  (e.g. tasko://vless://... or tasko://hy2://...)
 * - tasko://uuid@host:port?...     (alias of vless://)
 * - tasko:vless://...              (scheme-wrapped)
 * - normal vless:// / hy2:// / etc. pass through unchanged
 *
 * Never logs secrets/tokens.
 */
object ShieldTaskoImport {

    private const val TASKO_SCHEME = "tasko://"
    private const val TASKO_SCHEME_COMPACT = "tasko:"

    private val STANDARD_SCHEMES = listOf(
        "vless://", "vmess://", "trojan://", "ss://", "shadowsocks://",
        "hysteria2://", "hy2://", "socks://", "socks4://", "socks5://",
        "http://", "https://", "wireguard://", "wg://"
    )

    /** Returns a standard share URI string, or null when not a TASKO config link. */
    fun normalize(raw: String?): String? {
        val value = raw?.trim().orEmpty()
        if (value.isBlank()) return null
        if (isActivationLink(value)) return null

        val lower = value.lowercase()
        if (!lower.startsWith(TASKO_SCHEME_COMPACT)) {
            return value.takeIf { STANDARD_SCHEMES.any { lower.startsWith(it) } }
        }

        // Strip "tasko://" or "tasko:"
        var rest = when {
            lower.startsWith(TASKO_SCHEME) -> value.substring(TASKO_SCHEME.length)
            lower.startsWith(TASKO_SCHEME_COMPACT) -> value.substring(TASKO_SCHEME_COMPACT.length)
            else -> return null
        }.trimStart('/', ' ')

        if (rest.isBlank()) return null
        val restLower = rest.lowercase()

        // tasko://vless://... or tasko://hy2://...
        for (scheme in STANDARD_SCHEMES) {
            if (restLower.startsWith(scheme)) return rest
        }

        // tasko://?url=<encoded-standard-link>
        if (restLower.startsWith("?") || restLower.startsWith("import")) {
            extractInnerUrl(rest)?.let { return it }
        }

        // tasko://uuid@host:port?...#name  -> treat as VLESS alias
        if (looksLikeVlessPayload(rest)) {
            return "vless://$rest"
        }

        // Percent-encoded inner link
        val decoded = safeDecode(rest)
        if (decoded != null) {
            val dl = decoded.lowercase()
            for (scheme in STANDARD_SCHEMES) {
                if (dl.startsWith(scheme)) return decoded
            }
        }

        return null
    }

    fun isTaskoConfigLink(raw: String?): Boolean {
        val v = raw?.trim()?.lowercase().orEmpty()
        return v.startsWith(TASKO_SCHEME_COMPACT) && !isActivationLink(v)
    }

    fun isActivationLink(raw: String?): Boolean {
        val value = raw?.trim().orEmpty()
        if (value.isBlank()) return false
        return runCatching {
            val uri = URI(value)
            val scheme = uri.scheme?.lowercase().orEmpty()
            (scheme == ShieldConfig.ACTIVATION_SCHEME || scheme == ShieldConfig.LEGACY_ACTIVATION_SCHEME) &&
                (uri.host?.lowercase().orEmpty() == ShieldConfig.ACTIVATION_HOST)
        }.getOrDefault(false)
    }

    /** Apply branded default name when missing/generic; never alters real names. */
    fun brandRemark(remark: String?, fallback: String = "TASKO VPN"): String {
        val r = remark?.trim().orEmpty()
        if (r.isBlank() || r.equals("none", ignoreCase = true)) return fallback
        return r
    }

    private fun looksLikeVlessPayload(rest: String): Boolean {
        // uuid@host:port
        val at = rest.indexOf('@')
        val colon = rest.lastIndexOf(':')
        if (at <= 0 || colon <= at + 1) return false
        val hostPort = rest.substring(at + 1).substringBefore('?').substringBefore('#')
        val port = hostPort.substringAfterLast(':', "").toIntOrNull() ?: return false
        return port in 1..65535
    }

    private fun extractInnerUrl(rest: String): String? {
        val query = rest.substringAfter('?', "")
        if (query.isBlank()) return null
        val params = query.split('&')
        for (p in params) {
            val key = p.substringBefore('=').lowercase()
            val value = p.substringAfter('=', "")
            if (key == "url" || key == "config" || key == "link") {
                val decoded = safeDecode(value) ?: value
                val dl = decoded.lowercase()
                if (STANDARD_SCHEMES.any { dl.startsWith(it) }) return decoded
            }
        }
        return null
    }

    private fun safeDecode(value: String): String? = runCatching {
        URLDecoder.decode(value, "UTF-8")
    }.getOrNull()
}
