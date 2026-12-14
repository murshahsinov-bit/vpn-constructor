package com.v2ray.ang.core

import android.content.Context
import android.text.TextUtils
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.ConfigResult
import com.v2ray.ang.dto.CoreConfigContext
import com.v2ray.ang.dto.V2rayConfig
import com.v2ray.ang.dto.entities.ProfileEntry
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.dto.entities.RulesetItem
import com.v2ray.ang.enums.BalancerStrategyType
import com.v2ray.ang.enums.CoreResolvedType
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.extension.isNotNullEmpty
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.handler.SettingsManager
import com.v2ray.ang.shield.ShieldDirectRouting
import com.v2ray.ang.shield.ShieldMediaRouting
import com.v2ray.ang.shield.ShieldOperatorRouting
import com.v2ray.ang.shield.ShieldPrefs
import com.v2ray.ang.util.HttpUtil
import com.v2ray.ang.util.JsonUtil
import com.v2ray.ang.util.LogUtil
import com.v2ray.ang.util.PackageUidResolver
import com.v2ray.ang.util.Utils

object CoreConfigManager {
    private var initConfigCache: String? = null
    private var initConfigCacheWithTun: String? = null

    private fun isRuRelayAlive(link: String, timeoutMs: Int = 3000): Boolean {
        return try {
            val uri = java.net.URI(link.trim())
            val host = uri.host ?: return false
            val port = if (uri.port > 0) uri.port else 443
            java.net.Socket().use { socket ->
                socket.connect(java.net.InetSocketAddress(host, port), timeoutMs)
            }
            true
        } catch (_: Throwable) {
            false
        }
    }

    private fun buildRuRelayOutbound(link: String): V2rayConfig.OutboundBean? {
        return try {
            val profile = com.v2ray.ang.fmt.VlessFmt.parse(link) ?: return null
            val outbound = V2rayConfig.OutboundBean(protocol = EConfigType.VLESS.name.lowercase())
            outbound.tag = "ru-transit-relay"
            outbound.settings = V2rayConfig.OutboundBean.OutSettingsBean().apply {
                address = profile.server.orEmpty()
                port = profile.serverPort?.toIntOrNull() ?: 443
                id = profile.password.orEmpty()
                encryption = profile.method?.ifBlank { "none" } ?: "none"
                flow = profile.flow.orEmpty()
            }
            val stream = V2rayConfig.OutboundBean.StreamSettingsBean().apply {
                network = profile.network?.ifBlank { "tcp" } ?: "tcp"
                security = profile.security?.ifBlank { "" } ?: ""
            }
            // Minimal reality/tls/ws settings mapping for RU relay
            when (stream.security?.lowercase()) {
                "reality" -> {
                    stream.realitySettings = V2rayConfig.OutboundBean.StreamSettingsBean.TlsSettingsBean(
                        serverName = profile.sni.orEmpty(),
                        fingerprint = profile.fingerPrint?.ifBlank { "chrome" } ?: "chrome",
                        publicKey = profile.publicKey.orEmpty(),
                        shortId = profile.shortId.orEmpty(),
                        spiderX = profile.spiderX?.ifBlank { "/" } ?: "/",
                    )
                }
                "tls" -> {
                    stream.tlsSettings = V2rayConfig.OutboundBean.StreamSettingsBean.TlsSettingsBean(
                        allowInsecure = false,
                        serverName = profile.sni.orEmpty(),
                        fingerprint = profile.fingerPrint?.ifBlank { "chrome" } ?: "chrome",
                        alpn = profile.alpn?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() },
                    )
                }
            }
            when (stream.network?.lowercase()) {
                "ws" -> {
                    stream.wsSettings = V2rayConfig.OutboundBean.StreamSettingsBean.WsSettingsBean().apply {
                        path = profile.path?.ifBlank { "/" } ?: "/"
                        headers = mapOf("Host" to (profile.host?.ifBlank { profile.sni ?: "" } ?: (profile.sni ?: "")))
                    }
                }
                "grpc" -> {
                    stream.grpcSettings = V2rayConfig.OutboundBean.StreamSettingsBean.GrpcSettingsBean().apply {
                        serviceName = profile.path.orEmpty()
                    }
                }
            }
            stream.sockopt = V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().apply {
                dialerProxy = "zapret-desync"
            }
            outbound.streamSettings = stream
            outbound
        } catch (t: Throwable) {
            LogUtil.w(AppConfig.TAG, "buildRuRelayOutbound failed: ${t.message}")
            null
        }
    }

    private fun injectZapretDialer(config: com.v2ray.ang.dto.V2rayConfig, remarks: String?) {
        try {
            val policy = runCatching { com.v2ray.ang.shield.ShieldMasking.resolve() }.getOrNull()
            val fragPackets = policy?.fragmentPackets ?: "tlshello"
            val fragLength = policy?.fragmentLength ?: "2-5"
            val fragInterval = policy?.fragmentInterval ?: "1-2"
            val noiseDelay = policy?.noiseDelay ?: "5-15"
            val noisePacket = policy?.noisePacket ?: "10-20"

            val zapret = com.v2ray.ang.dto.V2rayConfig.OutboundBean(protocol = "freedom", tag = "zapret-desync").apply {
                settings = com.v2ray.ang.dto.V2rayConfig.OutboundBean.OutSettingsBean().apply {
                    domainStrategy = "UseIP"
                    noises = listOf(
                        com.v2ray.ang.dto.V2rayConfig.OutboundBean.OutSettingsBean.NoiseBean().apply {
                            type = "rand"
                            packet = noisePacket
                            delay = noiseDelay
                        }
                    )
                }
                streamSettings = com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().apply {
                    try {
                        val fm = com.google.gson.JsonObject()
                        val tcpArr = com.google.gson.JsonArray()
                        val frag = com.google.gson.JsonObject()
                        frag.addProperty("type", "fragment")
                        val fragSettings = com.google.gson.JsonObject()
                        fragSettings.addProperty("packets", fragPackets)
                        fragSettings.addProperty("length", fragLength)
                        // Xray finalmask "fragment" takes "delay", not "interval"; a wrong key
                        // makes the core reject the outbound and the whole config fails to start.
                        fragSettings.addProperty("delay", fragInterval)
                        fragSettings.addProperty("maxSplit", "100")
                        frag.add("settings", fragSettings)
                        tcpArr.add(frag)
                        fm.add("tcp", tcpArr)
                        finalmask = fm
                    } catch (_: Throwable) {}
                }
            }
            // Replace existing zapret-desync with preset-driven one (so preset rotation takes effect).
            config.outbounds.removeAll { it.tag == "zapret-desync" }
            config.outbounds.add(0, zapret)
            val remarkLower = (remarks ?: "").lowercase()
            val isReserve = remarkLower.contains("резерв") || remarkLower.contains("emergency") || remarkLower.contains("reserve")
            val isRuNoVpn = remarkLower.contains("прямой доступ") || remarkLower.contains("anti-dpi") || remarkLower.contains("ru ip") || remarkLower.contains("анти-dpi")
            val isTelegramOnly = remarkLower.contains("только telegram") || remarkLower.contains("telegram only") || (remarkLower.contains("telegram") && remarkLower.contains("only"))

            fun ensureDirectClean(): com.v2ray.ang.dto.V2rayConfig.OutboundBean {
                val existing = config.outbounds.firstOrNull { it.tag == "direct-clean" }
                if (existing != null) return existing
                val clean = com.v2ray.ang.dto.V2rayConfig.OutboundBean(protocol = "freedom", tag = "direct-clean").apply {
                    settings = com.v2ray.ang.dto.V2rayConfig.OutboundBean.OutSettingsBean().apply { domainStrategy = "UseIP" }
                }
                config.outbounds.add(clean)
                return clean
            }

            fun applyRuDirectRules(proxyTag: String) {
                ensureDirectClean()
                val rules = mutableListOf<V2rayConfig.RoutingBean.RulesBean>()
                // Telegram via proxy
                val tg = V2rayConfig.RoutingBean.RulesBean(outboundTag = proxyTag, type = "field")
                tg.domain = arrayListOf("domain:telegram.org", "domain:t.me", "domain:telegram.me", "domain:tdesktop.com", "domain:telegra.ph", "domain:tg.dev")
                tg.ip = arrayListOf("91.108.4.0/22", "91.108.8.0/22", "91.108.12.0/22", "91.108.16.0/22", "91.108.20.0/22", "91.108.56.0/22", "149.154.160.0/20", "185.76.151.0/24")
                rules.add(tg)
                // RU/banks/gov direct-clean (no fragment/noises)
                val ru = V2rayConfig.RoutingBean.RulesBean(outboundTag = "direct-clean", type = "field")
                ru.domain = arrayListOf(
                    "regexp:.*\\.ru$", "regexp:.*\\.xn--p1ai$", "regexp:.*\\.su$", "regexp:.*\\.рф$",
                    "domain:gosuslugi.ru", "domain:sberbank.ru", "domain:tinkoff.ru", "domain:tbank.ru",
                    "domain:vtb.ru", "domain:alfabank.ru", "domain:yandex.ru", "domain:vk.com", "domain:ok.ru", "domain:mail.ru"
                )
                rules.add(ru)
                // Everything else goes through zapret-desync (direct with fragment/noises)
                val rest = V2rayConfig.RoutingBean.RulesBean(outboundTag = "zapret-desync", type = "field", network = "tcp,udp")
                rules.add(rest)
                config.routing.domainStrategy = "AsIs"
                config.routing.rules = ArrayList(rules)
            }

            if (isTelegramOnly) {
                // Telegram-only: TG subnets/domains via proxy; rest direct.
                val proxyTag = config.outbounds.firstOrNull { it.protocol != "freedom" && it.tag != "block" }?.tag ?: "proxy"
                val rules = mutableListOf<V2rayConfig.RoutingBean.RulesBean>()
                val tg = V2rayConfig.RoutingBean.RulesBean(outboundTag = proxyTag, type = "field")
                tg.domain = arrayListOf("domain:telegram.org", "domain:t.me", "domain:telegram.me", "domain:tdesktop.com", "domain:telegra.ph", "domain:tg.dev")
                tg.ip = arrayListOf("91.108.4.0/22", "91.108.8.0/22", "91.108.12.0/22", "91.108.16.0/22", "91.108.20.0/22", "91.108.56.0/22", "149.154.160.0/20", "185.76.151.0/24")
                rules.add(tg)
                val rest = V2rayConfig.RoutingBean.RulesBean(outboundTag = "direct", type = "field", network = "tcp,udp")
                rules.add(rest)
                config.routing.domainStrategy = "AsIs"
                config.routing.rules = ArrayList(rules)
                // Ensure proxy outbounds dial via zapret-desync
                config.outbounds.forEach { out ->
                    if (out.tag == "zapret-desync" || out.tag == "direct" || out.tag == "direct-clean" || out.tag == "block") return@forEach
                    if (out.protocol == "freedom") return@forEach
                    val ss = out.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { out.streamSettings = it }
                    val so = ss.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { ss.sockopt = it }
                    if (so.dialerProxy.isNullOrEmpty()) so.dialerProxy = "zapret-desync"
                }
                return
            }

            if (isRuNoVpn) {
                // Direct access / Anti-DPI without VPN (RU IP): keep VpnService up, but route RU/banks clean direct,
                // Telegram via proxy (if any), rest via zapret-desync (fragment/noises) as direct freedom.
                val proxyTag = config.outbounds.firstOrNull { it.protocol != "freedom" && it.tag != "block" }?.tag ?: "zapret-desync"
                applyRuDirectRules(proxyTag)
                // Any non-freedom proxy outbound should still be reachable through zapret-desync
                config.outbounds.forEach { out ->
                    if (out.tag == "zapret-desync" || out.tag == "direct-clean" || out.tag == "direct" || out.tag == "block") return@forEach
                    if (out.protocol != "freedom") {
                        val ss = out.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { out.streamSettings = it }
                        val so = ss.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { ss.sockopt = it }
                        if (so.dialerProxy.isNullOrEmpty()) so.dialerProxy = "zapret-desync"
                    }
                }
                return
            }

            if (isReserve) {
                // Full 3-step cascade: zapret-desync (freedom+fragment+noises) -> vless(cdn-bridge) -> warp
                // Fallback to 2-step when WARP is unavailable: zapret-desync -> vless(cdn-bridge)
                val warpOut = config.outbounds.firstOrNull { it.tag == "warp-clean-exit" || (it.protocol == "wireguard" && it.tag?.contains("warp") == true) }
                val cdnOut = config.outbounds.firstOrNull { it.tag == "cdn-bridge" || it.tag?.contains("cdn") == true }
                if (cdnOut != null) {
                    // cdn-bridge dials through zapret-desync
                    val cdnSs = cdnOut.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { cdnOut.streamSettings = it }
                    val cdnSo = cdnSs.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { cdnSs.sockopt = it }
                    cdnSo.dialerProxy = "zapret-desync"

                    if (warpOut != null) {
                        // warp dials through cdn-bridge; ensure MTU 1280
                        warpOut.settings?.mtu = 1280
                        val wSs = warpOut.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { warpOut.streamSettings = it }
                        val wSo = wSs.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { wSs.sockopt = it }
                        wSo.dialerProxy = cdnOut.tag
                        config.routing.domainStrategy = "AsIs"
                        config.routing.rules = arrayListOf(V2rayConfig.RoutingBean.RulesBean(outboundTag = warpOut.tag ?: "warp-clean-exit", type = "field", network = "tcp,udp"))
                    } else {
                        // Fallback to 2-step: route through cdn-bridge only
                        config.routing.domainStrategy = "AsIs"
                        config.routing.rules = arrayListOf(V2rayConfig.RoutingBean.RulesBean(outboundTag = cdnOut.tag ?: "cdn-bridge", type = "field", network = "tcp,udp"))
                    }
                    // Any other proxy outbounds should not bypass the chain
                    config.outbounds.forEach { out ->
                        val tag = out.tag.orEmpty()
                        if (tag == "zapret-desync" || tag == "direct" || tag == "direct-clean" || tag == "block") return@forEach
                        if (tag == cdnOut.tag || tag == warpOut?.tag) return@forEach
                        if (out.protocol == "freedom") return@forEach
                        val ss = out.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { out.streamSettings = it }
                        val so = ss.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { ss.sockopt = it }
                        so.dialerProxy = "zapret-desync"
                    }
                    return
                }
                // No cdn-bridge: fall back to direct proxy through zapret-desync
            }

            val isStrict = !isRuNoVpn && (remarkLower.contains("строг") || remarkLower.contains("strict") || remarkLower.contains("ru bypass"))
            if (isStrict) {
                val ruLinks = runCatching { ShieldPrefs.getRuRelayLinks() }.getOrDefault(emptyList())
                val ruLink = ruLinks.firstOrNull { isRuRelayAlive(it, 3000) }
                val ruOutbound = ruLink?.let { buildRuRelayOutbound(it) }
                if (ruOutbound != null) {
                    if (config.outbounds.none { it.tag == "ru-transit-relay" }) {
                        config.outbounds.add(1, ruOutbound)
                    }
                    // Chain: foreign proxy outbounds -> ru-transit-relay -> zapret-desync
                    config.outbounds.forEach { out ->
                        if (out.tag == "zapret-desync" || out.tag == "ru-transit-relay" || out.tag == "direct" || out.tag == "direct-clean" || out.tag == "block") return@forEach
                        if (out.protocol == "freedom" && out.tag != "proxy") return@forEach
                        val ss = out.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { out.streamSettings = it }
                        val so = ss.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { ss.sockopt = it }
                        so.dialerProxy = "ru-transit-relay"
                    }
                    return
                }
                // If no live RU relay, fall back to direct connection through zapret-desync (default path below).
            }

            // Default: set dialerProxy on all proxy outbounds to zapret-desync
            config.outbounds.forEach { out ->
                if (out.tag == "zapret-desync" || out.tag == "direct" || out.tag == "direct-clean" || out.tag == "block") return@forEach
                if (out.protocol == "freedom" && out.tag != "proxy") return@forEach
                val ss = out.streamSettings ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean().also { out.streamSettings = it }
                val so = ss.sockopt ?: com.v2ray.ang.dto.V2rayConfig.OutboundBean.StreamSettingsBean.SockoptBean().also { ss.sockopt = it }
                if (so.dialerProxy.isNullOrEmpty()) {
                    so.dialerProxy = "zapret-desync"
                }
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "injectZapretDialer failed: ${e.message}")
        }
    }

    //region get config function

    /**
     * Build the runtime configuration for normal startup.
     */
    fun getV2rayConfig(context: Context, guid: String): ConfigResult {
        try {
            val configContext = CoreConfigContextBuilder.build(context, guid)
                ?: return ConfigResult(
                    status = false,
                    guid = guid,
                    errorMessage = "Failed to build config context"
                )
            if (configContext.isCustom) {
                return buildV2rayCustomConfig(configContext)
            }
            val v2rayConfig = buildUnifiedConfig(configContext)
            val remarks = com.v2ray.ang.handler.MmkvManager.decodeServerConfig(guid)?.remarks
            injectZapretDialer(v2rayConfig, remarks)
            return toConfigResult(configContext, v2rayConfig)
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to get V2ray config", e)
            return ConfigResult(
                status = false,
                guid = guid,
                errorMessage = "Failed to get V2ray config: ${e.message ?: e.javaClass.simpleName}"
            )
        }
    }

    /**
     * Build a lightweight configuration for latency testing.
     *
     * The core flow is reused, then non-essential sections are removed.
     */
    fun getV2rayConfig4Speedtest(context: Context, guid: String): ConfigResult {
        try {
            val configContext = CoreConfigContextBuilder.build(context, guid)
                ?: return ConfigResult(
                    status = false,
                    guid = guid,
                    errorMessage = "Failed to build config context"
                )
            if (configContext.isCustom) {
                return buildV2rayCustomConfig(configContext)
            }
            val v2rayConfig = buildUnifiedConfig(configContext)
            val remarks = com.v2ray.ang.handler.MmkvManager.decodeServerConfig(guid)?.remarks
            injectZapretDialer(v2rayConfig, remarks)
            postProcessForSpeedtest(v2rayConfig)

            return toConfigResult(configContext, v2rayConfig)
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to get V2ray config for speedtest", e)
            return ConfigResult(
                status = false,
                guid = guid,
                errorMessage = "Failed to get V2ray config: ${e.message ?: e.javaClass.simpleName}"
            )
        }
    }

    /**
     * Build configuration for custom profiles.
     */
    /**
     * Smart-DNS for imported JSON profiles.
     *
     * Custom configs bypass the generated-config DNS builder, so the AI/RU resolvers are
     * merged straight into the profile's `dns` section: ChatGPT/Gemini/Claude resolve to
     * IPv4 through dns-ai/xbox-dns/comms.one, Russian domains through Yandex DoH.
     */
    private fun injectSmartDns(json: JsonObject) {
        val dns = json.get("dns")?.takeIf { it.isJsonObject }?.asJsonObject
            ?: JsonObject().also { json.add("dns", it) }
        val existingServers = dns.get("servers")?.takeIf { it.isJsonArray }?.asJsonArray
        val kept = JsonArray()
        existingServers?.forEach { elem ->
            val address = elem.takeIf { it.isJsonObject }?.asJsonObject
                ?.get("address")?.takeIf { it.isJsonPrimitive }?.asString
            val smart = address != null &&
                (address == AppConfig.SMART_DNS_RU || AppConfig.SMART_DNS_AI_SERVERS.contains(address))
            if (!smart) kept.add(elem)
        }

        fun smartEntry(address: String, domains: List<String>): JsonObject = JsonObject().apply {
            addProperty("address", address)
            add("domains", JsonArray().apply { domains.forEach { add(it) } })
            addProperty("skipFallback", true)
            addProperty("queryStrategy", "UseIPv4")
        }

        val merged = JsonArray()
        merged.add(smartEntry(AppConfig.SMART_DNS_RU, AppConfig.SMART_DNS_RU_DOMAINS))
        AppConfig.SMART_DNS_AI_SERVERS.forEach { merged.add(smartEntry(it, AppConfig.SMART_DNS_AI_DOMAINS)) }
        kept.forEach { merged.add(it) }
        val general = JsonObject().apply {
            addProperty("address", AppConfig.SMART_DNS_GENERAL)
            addProperty("queryStrategy", "UseIPv4")
        }
        merged.add(general)
        dns.add("servers", merged)
    }

    private fun buildV2rayCustomConfig(configContext: CoreConfigContext): ConfigResult {
        val context = configContext.context
        val raw = MmkvManager.decodeServerRaw(configContext.guid)
            ?: return ConfigResult(
                status = false,
                guid = configContext.guid,
                errorMessage = "Failed to build config context, config is empty"
            )
        val result = ConfigResult(true, configContext.guid, raw)

        val json = JsonUtil.parseString(raw)?.takeIf { it.isJsonObject }?.asJsonObject ?: return result

        // Inject or remove traffic statistics configuration based on user preference
        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_SPEED_ENABLED) == true) {
            if (!json.has("stats")) {
                json.add("stats", JsonObject())
            }
            if (!json.has("policy")) {
                val policyObj = JsonObject()
                val systemObj = JsonObject()
                systemObj.addProperty("statsOutboundUplink", true)
                systemObj.addProperty("statsOutboundDownlink", true)
                policyObj.add("system", systemObj)
                json.add("policy", policyObj)
            }
        } else {
            json.remove("stats")
            // Keep user-defined policy levels, only strip the stats-related system block
            json.get("policy")?.takeIf { it.isJsonObject }?.asJsonObject?.let { policy ->
                policy.remove("system")
                if (policy.entrySet().isEmpty()) {
                    json.remove("policy")
                }
            }
        }

        // Free-node guard: limit per-connection buffers/idle so weak public nodes
        // are not saturated by a single client.
        val policyObj = json.get("policy")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also {
            json.add("policy", it)
        }
        val levelsObj = policyObj.get("levels")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also {
            policyObj.add("levels", it)
        }
        val level0 = levelsObj.get("0")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also {
            levelsObj.add("0", it)
        }
        level0.addProperty("bufferSize", 256)
        level0.addProperty("connIdle", 120)
        level0.addProperty("uplinkOnly", 2)
        level0.addProperty("downlinkOnly", 3)

        // The panel's JSON profiles ship without inbounds. The app still needs its local SOCKS
        // listener: health probes, latency fallback and manual testing all go through it.
        injectSmartDns(json)
        val inboundsJson = json.get("inbounds")?.takeIf { it.isJsonArray }?.asJsonArray
            ?: JsonArray().also { json.add("inbounds", it) }
        val socksNotExists = inboundsJson.none { elem ->
            elem.isJsonObject && elem.asJsonObject.get("protocol")
                ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isString }
                ?.asString == "socks"
        }
        if (socksNotExists) {
            val templateConfig = initV2rayConfig(configContext)
            templateConfig.inbounds.firstOrNull { it.protocol == "socks" }?.let { inboundSocks ->
                inboundSocks.listen = AppConfig.LOOPBACK
                inboundSocks.port = SettingsManager.getSocksPort()
                inboundSocks.tag = "socks"
                inboundSocks.settings = (inboundSocks.settings
                    ?: V2rayConfig.InboundBean.InSettingsBean()).apply {
                    auth = "noauth"
                    udp = true
                }
                JsonUtil.parseString(JsonUtil.toJson(inboundSocks))?.let { inboundsJson.add(it) }
            }
        }

        if (!needTun()) {
            return JsonUtil.toJsonPretty(json)?.let { ConfigResult(true, configContext.guid, it) } ?: result
        }

        // Check whether package names need to be replaced with UIDs
        if (SettingsManager.canUseProcessRouting()) {
            val rulesJson = json.get("routing")?.takeIf { it.isJsonObject }?.asJsonObject
                ?.get("rules")?.takeIf { it.isJsonArray }?.asJsonArray
                ?: JsonArray()

            for (elem in rulesJson) {
                val rule = elem.takeIf { it.isJsonObject }?.asJsonObject ?: continue
                val process = rule.get("process")?.takeIf { it.isJsonArray }?.asJsonArray ?: continue
                val packages = process.mapNotNull {
                    it.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isString }?.asString
                }.takeIf { it.isNotEmpty() } ?: continue
                val uids = PackageUidResolver.packageNamesToUids(context, packages).takeIf { it.isNotEmpty() } ?: continue

                rule.add("process", JsonArray().apply { uids.forEach { add(it) } })
            }
        }

        // check if tun inbound exists
        val tunNotExists = inboundsJson.none { elem ->
            elem.isJsonObject && elem.asJsonObject.get("protocol")
                ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isString }
                ?.asString == "tun"
        }

        if (tunNotExists) {
            // add tun inbound from template
            val templateConfig = initV2rayConfig(configContext)
            templateConfig.inbounds.firstOrNull { it.tag == "tun" }?.let { inboundTun ->
                inboundTun.settings?.mtu = SettingsManager.getVpnMtu()
                inboundsJson.add(JsonUtil.parseString(JsonUtil.toJson(inboundTun)))
            }
        }

        return JsonUtil.toJsonPretty(json)?.let { ConfigResult(true, configContext.guid, it) } ?: result
    }

    /**
     * Build one unified configuration for every non-custom profile type.
     *
     * The analyzed outbound plan is consumed in order and converted to concrete
     * outbounds before routing, DNS, and runtime extras are assembled.
     */
    private fun buildUnifiedConfig(configContext: CoreConfigContext): V2rayConfig {
        require(configContext.resolvedOutbounds.isNotEmpty()) { "resolvedOutbounds must not be empty for a non-CUSTOM context" }
        val primaryResolvedOutbound = configContext.resolvedOutbounds.first()

        val v2rayConfig = initV2rayConfig(configContext)
        v2rayConfig.log.loglevel = MmkvManager.decodeSettingsString(AppConfig.PREF_LOGLEVEL) ?: "warning"
        v2rayConfig.remarks = primaryResolvedOutbound.entry.profile.remarks

        configureInbounds(v2rayConfig)

        if (v2rayConfig.outbounds.isNotEmpty()) {
            v2rayConfig.outbounds.removeAt(0)
        }
        val existingTags = v2rayConfig.outbounds.mapTo(mutableSetOf()) { it.tag }
        val policyGroupBalancerTags = mutableMapOf<String, String>()
        val balancerStrategies = mutableListOf<BalancerStrategy>()

        // resolvedOutbounds is a single ordered plan: index 0 is primary and must be prepended,
        // the rest are routing outbounds and can be appended.
        configContext.resolvedOutbounds.forEachIndexed { index, spec ->
            buildOutbounds(
                resolvedOutbound = spec,
                prepend = index == 0,
                existingTags = existingTags,
                v2rayConfig = v2rayConfig,
                policyGroupBalancerTags = policyGroupBalancerTags,
                balancerStrategies = balancerStrategies,
            )
        }

        // User routing rules (policyGroupBalancerTags rewrites TAG_PROXY→balancer when main is POLICYGROUP).
        configureRouting(configContext, v2rayConfig, policyGroupBalancerTags)
        // ShieldVPN: YouTube always rides the tunnel, never the throttled direct path.
        runCatching { ShieldMediaRouting.apply(v2rayConfig) }
            .onFailure { LogUtil.w(AppConfig.TAG, "media routing injection failed: ${it.message}") }
        // ShieldVPN: the panel host must leave directly, otherwise a refresh made
        // while the tunnel is up is rejected by the panel.
        runCatching { ShieldDirectRouting.apply(v2rayConfig) }
            .onFailure { LogUtil.w(AppConfig.TAG, "direct routing injection failed: ${it.message}") }
        // ShieldVPN: domain hints from the operator whitelist ride the Auto-selected node.
        runCatching { ShieldOperatorRouting.apply(v2rayConfig, ShieldPrefs.operatorPlmn()) }
            .onFailure { LogUtil.w(AppConfig.TAG, "operator routing injection failed: ${it.message}") }
        configureFakeDns(v2rayConfig)
        configureDns(configContext, v2rayConfig, policyGroupBalancerTags)
        configureLocalDns(configContext, v2rayConfig)
        configureRootModeDns(v2rayConfig)

        // (added by getDns / getCustomLocalDns) to use the balancer, then add
        // the catch-all balancer rule.
        if (primaryResolvedOutbound.resolvedType == CoreResolvedType.POLICYGROUP) {
            if (v2rayConfig.routing.domainStrategy == "IPIfNonMatch") {
                v2rayConfig.routing.rules.add(
                    V2rayConfig.RoutingBean.RulesBean(
                        ip = arrayListOf("0.0.0.0/0", "::/0"),
                        balancerTag = AppConfig.TAG_BALANCER,
                    )
                )
            } else {
                v2rayConfig.routing.rules.add(
                    V2rayConfig.RoutingBean.RulesBean(
                        network = "tcp,udp",
                        balancerTag = AppConfig.TAG_BALANCER,
                    )
                )
            }
        }

        // ShieldVPN: enforce WHITE_RUSSIA split for every built config.
        runCatching { com.v2ray.ang.shield.ShieldRuSplitRouting.apply(v2rayConfig) }
            .onFailure { LogUtil.w(AppConfig.TAG, "RU split routing injection failed: ${it.message}") }

        applyObservability(v2rayConfig, balancerStrategies)
        applySpeedDisabled(v2rayConfig)
        resolveOutboundDomainsToHosts(v2rayConfig)

        return v2rayConfig
    }

    /**
     * Convert one analyzed outbound entry into concrete outbounds and register
     * them to the runtime configuration.
     */
    private fun buildOutbounds(
        resolvedOutbound: CoreConfigContext.ResolvedOutbound,
        prepend: Boolean,
        existingTags: MutableSet<String>,
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: MutableMap<String, String>,
        balancerStrategies: MutableList<BalancerStrategy>,
    ) {
        if (resolvedOutbound.tag in existingTags) {
            LogUtil.w(AppConfig.TAG, "Resolved outbound tag '${resolvedOutbound.tag}' already exists, skipping duplicated entry")
            return
        }

        when (resolvedOutbound.resolvedType) {
            CoreResolvedType.NORMAL -> handleNormalResolvedOutbound(
                resolvedOutbound = resolvedOutbound,
                prepend = prepend,
                existingTags = existingTags,
                v2rayConfig = v2rayConfig,
            )

            CoreResolvedType.PROXYCHAIN -> handleProxyChainResolvedOutbound(
                resolvedOutbound = resolvedOutbound,
                prepend = prepend,
                existingTags = existingTags,
                v2rayConfig = v2rayConfig,
            )

            CoreResolvedType.POLICYGROUP -> handlePolicyGroupResolvedOutbound(
                resolvedOutbound = resolvedOutbound,
                prepend = prepend,
                existingTags = existingTags,
                v2rayConfig = v2rayConfig,
                policyGroupBalancerTags = policyGroupBalancerTags,
                balancerStrategies = balancerStrategies,
            )
        }
    }

    /**
     * Build and insert a single-node outbound entry.
     */
    private fun handleNormalResolvedOutbound(
        resolvedOutbound: CoreConfigContext.ResolvedOutbound,
        prepend: Boolean,
        existingTags: MutableSet<String>,
        v2rayConfig: V2rayConfig,
    ) {
        val p = resolvedOutbound.resolvedEntries.firstOrNull() ?: run {
            LogUtil.w(AppConfig.TAG, "NORMAL resolved outbound '${resolvedOutbound.tag}' has empty resolvedProfiles, skipping")
            return
        }
        val converted = convertProfile2Outbounds(p)
        val outbound = converted.firstOrNull() ?: run {
            LogUtil.w(AppConfig.TAG, "Could not convert NORMAL resolved outbound '${resolvedOutbound.tag}' profile to outbound, skipping")
            return
        }
        outbound.tag = resolvedOutbound.tag
        val companions = converted.drop(1).filter { it.tag !in existingTags }
        if (prepend) {
            v2rayConfig.outbounds.add(0, outbound)
            companions.reversed().forEach { v2rayConfig.outbounds.add(1, it) }
        } else {
            v2rayConfig.outbounds.add(outbound)
            companions.forEach { v2rayConfig.outbounds.add(it) }
        }
        existingTags.add(resolvedOutbound.tag)
        companions.forEach { existingTags.add(it.tag) }
    }

    /**
     * Build and insert a multi-hop chain entry.
     */
    private fun handleProxyChainResolvedOutbound(
        resolvedOutbound: CoreConfigContext.ResolvedOutbound,
        prepend: Boolean,
        existingTags: MutableSet<String>,
        v2rayConfig: V2rayConfig,
    ) {
        val chainCompanions = mutableListOf<V2rayConfig.OutboundBean>()
        val chainOutbounds = resolvedOutbound.resolvedEntries
            .mapNotNull { entry ->
                val converted = convertProfile2Outbounds(entry)
                val main = converted.firstOrNull() ?: return@mapNotNull null
                converted.drop(1).forEach { c -> if (c.tag !in existingTags && chainCompanions.none { it.tag == c.tag }) chainCompanions.add(c) }
                main
            }
            .toMutableList()
        if (chainOutbounds.isEmpty()) {
            LogUtil.w(AppConfig.TAG, "PROXYCHAIN resolved outbound '${resolvedOutbound.tag}' has no valid profiles, skipping")
            return
        }
        if (chainOutbounds.size == 1) {
            val outbound = chainOutbounds.first()
            outbound.tag = resolvedOutbound.tag
            if (prepend) {
                v2rayConfig.outbounds.add(0, outbound)
                chainCompanions.reversed().forEach { v2rayConfig.outbounds.add(1, it) }
            } else {
                v2rayConfig.outbounds.add(outbound)
                chainCompanions.forEach { v2rayConfig.outbounds.add(it) }
            }
            existingTags.add(resolvedOutbound.tag)
            chainCompanions.forEach { existingTags.add(it.tag) }
            return
        }

        val chainTags = chainOutbounds.mapIndexed { index, _ ->
            if (index == 0) {
                resolvedOutbound.tag
            } else {
                "${AppConfig.TAG_PROXY}-${resolvedOutbound.tag}-$index"
            }
        }
        if (chainTags.any { it in existingTags }) {
            LogUtil.w(
                AppConfig.TAG,
                "PROXYCHAIN resolved outbound '${resolvedOutbound.tag}' has colliding hop tags, skipping"
            )
            return
        }

        chainOutbounds.forEachIndexed { index, outbound ->
            outbound.tag = chainTags[index]
        }
        for (i in 0 until chainOutbounds.size - 1) {
            chainOutbounds[i].ensureSockopt().dialerProxy = chainOutbounds[i + 1].tag
        }

        if (prepend) {
            v2rayConfig.outbounds.addAll(0, chainOutbounds)
            chainCompanions.reversed().forEach { v2rayConfig.outbounds.add(chainOutbounds.size, it) }
        } else {
            v2rayConfig.outbounds.addAll(chainOutbounds)
            chainCompanions.forEach { v2rayConfig.outbounds.add(it) }
        }
        chainOutbounds.forEach { existingTags.add(it.tag) }
        chainCompanions.forEach { existingTags.add(it.tag) }
    }

    /**
     * Build and insert a policy-group entry and its balancer metadata.
     */
    private fun handlePolicyGroupResolvedOutbound(
        resolvedOutbound: CoreConfigContext.ResolvedOutbound,
        prepend: Boolean,
        existingTags: MutableSet<String>,
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: MutableMap<String, String>,
        balancerStrategies: MutableList<BalancerStrategy>,
    ) {
        val companionsToAdd = mutableListOf<V2rayConfig.OutboundBean>()
        val memberPairs = resolvedOutbound.resolvedEntries.mapNotNull { entry ->
            val converted = convertProfile2Outbounds(entry)
            val main = converted.firstOrNull() ?: return@mapNotNull null
            converted.drop(1).forEach { c -> if (c.tag !in existingTags && companionsToAdd.none { it.tag == c.tag }) companionsToAdd.add(c) }
            main to entry.profile
        }
        if (memberPairs.isEmpty()) {
            LogUtil.w(AppConfig.TAG, "POLICYGROUP resolved outbound '${resolvedOutbound.tag}' has no valid member outbounds, skipping")
            return
        }

        val memberTagPrefix = "${AppConfig.TAG_PROXY}-${resolvedOutbound.tag}-"
        val membersToAdd = mutableListOf<V2rayConfig.OutboundBean>()
        memberPairs.forEachIndexed { index, (outbound, profile) ->
            val memberTag = "$memberTagPrefix${index + 1}-${profile.remarks.trim()}"
            if (memberTag in existingTags) {
                return@forEachIndexed
            }
            outbound.tag = memberTag
            membersToAdd.add(outbound)
            existingTags.add(memberTag)
        }

        if (membersToAdd.isEmpty()) {
            LogUtil.w(
                AppConfig.TAG,
                "POLICYGROUP resolved outbound '${resolvedOutbound.tag}' produced no unique member tags, skipping"
            )
            return
        }

        if (prepend) {
            v2rayConfig.outbounds.addAll(0, membersToAdd)
            companionsToAdd.reversed().forEach { v2rayConfig.outbounds.add(membersToAdd.size, it) }
        } else {
            v2rayConfig.outbounds.addAll(membersToAdd)
            companionsToAdd.forEach { v2rayConfig.outbounds.add(it) }
        }
        companionsToAdd.forEach { existingTags.add(it.tag) }

        val balancerTag = if (resolvedOutbound.tag == AppConfig.TAG_PROXY) {
            AppConfig.TAG_BALANCER
        } else {
            "${AppConfig.TAG_BALANCER_PRE}-${resolvedOutbound.tag}"
        }
        val strategyType = BalancerStrategyType.from(resolvedOutbound.entry.profile.policyGroupType)
        val fallbackTag = resolvePolicyGroupFallbackTag(strategyType, resolvedOutbound.entry.profile, membersToAdd.first().tag)
        val strategy = buildBalancerStrategy(
            strategyType = strategyType,
            selector = listOf(memberTagPrefix),
            balancerTag = balancerTag,
            fallbackTag = fallbackTag,
        )
        val existingBalancers = v2rayConfig.routing.balancers?.toMutableList() ?: mutableListOf()
        if (existingBalancers.none { it.tag == balancerTag }) {
            existingBalancers.add(strategy.balancer)
            v2rayConfig.routing.balancers = existingBalancers
        }
        balancerStrategies.add(strategy)
        policyGroupBalancerTags[resolvedOutbound.tag] = balancerTag
    }

    internal fun resolvePolicyGroupFallbackTag(
        strategyType: BalancerStrategyType,
        profile: ProfileItem,
        firstMemberTag: String,
    ): String? {
        if (strategyType.requiresObservatory || strategyType.requiresBurstObservatory) {
            // Missing or failed probes must not let a matched rule use Xray's default outbound.
            return firstMemberTag
        }
        return if (strategyType.supportsObservatory && profile.policyGroupTestOutbounds != false) {
            profile.policyGroupFallbackTag
                ?.takeIf { it.isNotEmpty() && it != AppConfig.TAG_PROXY }
            // Xray excludes dead random/roundRobin candidates only when fallbackTag is set;
            // without this default, an enabled empty field creates no observatory.
                ?: firstMemberTag
        } else null
    }

    internal fun shouldUseStandardObservatory(strategyType: BalancerStrategyType, fallbackTag: String?): Boolean =
        strategyType.requiresObservatory || (strategyType.supportsObservatory && fallbackTag != null)

    /**
     * Trim runtime sections that are not needed for latency testing.
     */
    private fun postProcessForSpeedtest(v2rayConfig: V2rayConfig) {
        v2rayConfig.log.loglevel = MmkvManager.decodeSettingsString(AppConfig.PREF_LOGLEVEL) ?: "warning"
        v2rayConfig.inbounds.clear()
        v2rayConfig.routing.rules.clear()
        v2rayConfig.dns = null
        v2rayConfig.fakedns = null
        v2rayConfig.stats = null
        v2rayConfig.policy = null
        v2rayConfig.outbounds.forEach { key -> key.mux = null }
    }

    /**
     * Serialize a runtime configuration into a standard result object.
     */
    private fun toConfigResult(configContext: CoreConfigContext, v2rayConfig: V2rayConfig): ConfigResult {
        return ConfigResult(
            status = true,
            guid = configContext.guid,
            content = JsonUtil.toJsonPretty(v2rayConfig) ?: ""
        )
    }

    /**
     * Load the base template from cache or assets and parse it.
     */
    private fun initV2rayConfig(configContext: CoreConfigContext): V2rayConfig {
        val context = configContext.context
        val assets: String
        if (needTun()) {
            assets = initConfigCacheWithTun ?: Utils.readTextFromAssets(context, "v2ray_config_with_tun.json")
            if (TextUtils.isEmpty(assets)) {
                error("Missing asset: v2ray_config_with_tun.json")
            }
            initConfigCacheWithTun = assets
        } else {
            assets = initConfigCache ?: Utils.readTextFromAssets(context, "v2ray_config.json")
            if (TextUtils.isEmpty(assets)) {
                error("Missing asset: v2ray_config.json")
            }
            initConfigCache = assets
        }
        return JsonUtil.fromJson(assets, V2rayConfig::class.java)
            ?: error("Failed to parse config template")
    }


    //endregion


    //region some sub function

    private fun needTun(): Boolean {
        return SettingsManager.isVpnMode() && !SettingsManager.isUsingHevTun()
    }

    /**
     * Configure inbound listeners and related runtime options.
     */
    private fun configureInbounds(v2rayConfig: V2rayConfig) {
        val vpn = SettingsManager.isVpnMode()
        val useHev = SettingsManager.isUsingHevTun()
        val forcedByHev = vpn && useHev
        val forcedBySocksRoot = SettingsManager.isRootMode()
                || MmkvManager.decodeSettingsBool(AppConfig.PREF_ROOT_LAN_SHARING)

        val enableLocalProxy = forcedByHev || forcedBySocksRoot || MmkvManager.decodeSettingsBool(AppConfig.PREF_ENABLE_LOCAL_PROXY, true)

        val socksPort = SettingsManager.getSocksPort()
        val socksUsername = SettingsManager.getSocksUsername()
        val socksPassword = SettingsManager.getSocksPassword()
        val inbound1 = v2rayConfig.inbounds[0]
        if (inbound1.settings == null) {
            inbound1.settings = V2rayConfig.InboundBean.InSettingsBean()
        }

        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_PROXY_SHARING) != true) {
            inbound1.listen = AppConfig.LOOPBACK
        }
        inbound1.port = socksPort
        inbound1.settings?.udp = MmkvManager.decodeSettingsBool(AppConfig.PREF_SOCKS_ENABLE_UDP, AppConfig.DEFAULT_SOCKS_ENABLE_UDP)
        if (socksUsername != null && socksPassword != null) {
            inbound1.settings?.auth = "password"
            inbound1.settings?.accounts = listOf(
                V2rayConfig.InboundBean.InSettingsBean.SocksAccountBean(
                    user = socksUsername,
                    pass = socksPassword
                )
            )
        } else {
            inbound1.settings?.auth = "noauth"
            inbound1.settings?.accounts = null
        }
        val fakedns = MmkvManager.decodeSettingsBool(AppConfig.PREF_FAKE_DNS_ENABLED) == true
        val sniffAllTlsAndHttp =
            MmkvManager.decodeSettingsBool(AppConfig.PREF_SNIFFING_ENABLED, true) != false
        inbound1.sniffing?.enabled = fakedns || sniffAllTlsAndHttp
        inbound1.sniffing?.routeOnly =
            MmkvManager.decodeSettingsBool(AppConfig.PREF_ROUTE_ONLY_ENABLED, false)
        if (!sniffAllTlsAndHttp) {
            inbound1.sniffing?.destOverride?.clear()
        }
        if (fakedns) {
            inbound1.sniffing?.destOverride?.add("fakedns")
        }

        if (!Utils.isXray()) {
            val inbound2 = JsonUtil.fromJson(JsonUtil.toJson(inbound1), V2rayConfig.InboundBean::class.java)
                ?: error("Failed to clone inbound template")
            inbound2.tag = EConfigType.HTTP.name.lowercase()
            inbound2.port = SettingsManager.getHttpPort()
            inbound2.protocol = EConfigType.HTTP.name.lowercase()
            inbound2.settings?.auth = null
            inbound2.settings?.udp = null
            v2rayConfig.inbounds.add(inbound2)
        }

        if (!enableLocalProxy) {
            v2rayConfig.inbounds.removeIf { it.protocol == "socks" || it.protocol == "http" }
        }

        if (needTun()) {
            val inboundTun = v2rayConfig.inbounds.firstOrNull { e -> e.tag == "tun" }
            inboundTun?.settings?.mtu = SettingsManager.getVpnMtu()
            inboundTun?.sniffing = inbound1.sniffing
        }
    }

    /**
     * Enable fake DNS when local DNS and fake DNS are both enabled.
     */
    private fun configureFakeDns(v2rayConfig: V2rayConfig) {
        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_LOCAL_DNS_ENABLED) == true
            && MmkvManager.decodeSettingsBool(AppConfig.PREF_FAKE_DNS_ENABLED) == true
        ) {
            v2rayConfig.fakedns = listOf(V2rayConfig.FakednsBean())
        }
    }

    /**
     * Collect domain rules that target one outbound tag.
     */
    private fun collectUserRuleDomainsByTag(tag: String): ArrayList<String> {
        val domain = ArrayList<String>()

        val rulesetItems = MmkvManager.decodeRoutingRulesets()
        rulesetItems?.forEach { key ->
            if (key.enabled && key.outboundTag == tag && !key.domain.isNullOrEmpty()) {
                key.domain?.forEach {
                    domain.add(it)
                }
            }
        }

        return domain
    }

    /**
     * Collect domain rules that target non-builtin outbound tags.
     */
    private fun collectCustomOutboundDomains(): ArrayList<String> {
        val domain = ArrayList<String>()

        val rulesetItems = MmkvManager.decodeRoutingRulesets()
        rulesetItems?.forEach { key ->
            if (key.enabled && !AppConfig.BUILTIN_OUTBOUND_TAGS.contains(key.outboundTag)
                && !key.domain.isNullOrEmpty()
            ) {
                key.domain?.forEach {
                    domain.add(it)
                }
            }
        }

        return domain
    }

    /**
     * Configure local DNS inbounds, outbounds, and routing rules.
     */
    private fun configureLocalDns(configContext: CoreConfigContext, v2rayConfig: V2rayConfig) {
        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_LOCAL_DNS_ENABLED) != true) {
            return
        }

        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_FAKE_DNS_ENABLED) == true) {
            val geositeCn = arrayListOf(AppConfig.GEOSITE_CN)
            val routingDomains = configContext.routingDomainRules
                .asSequence()
                .filter { it.outboundTag != AppConfig.TAG_BLOCKED }
                .flatMap { it.domain.asSequence() }
                .toList()
                .distinct()
            val finalDomain = geositeCn + routingDomains
            // fakedns with all domains to make it always top priority
            v2rayConfig.dns?.servers?.add(
                0,
                V2rayConfig.DnsBean.ServersBean(
                    address = "fakedns",
                    domains = finalDomain
                )
            )
        }

        if (SettingsManager.isVpnMode()) {
            if (SettingsManager.isUsingHevTun()) {
                //hev-socks5-tunnel dns routing
                v2rayConfig.routing.rules.add(
                    0, V2rayConfig.RoutingBean.RulesBean(
                        inboundTag = arrayListOf("socks"),
                        outboundTag = "dns-out",
                        port = "53",
                    )
                )
            } else {
                v2rayConfig.routing.rules.add(
                    0, V2rayConfig.RoutingBean.RulesBean(
                        inboundTag = arrayListOf("tun"),
                        outboundTag = "dns-out",
                        port = "53",
                    )
                )
            }
        }

        // DNS outbound
        if (v2rayConfig.outbounds.none { e -> e.protocol == "dns" && e.tag == "dns-out" }) {
            v2rayConfig.outbounds.add(
                V2rayConfig.OutboundBean(
                    protocol = "dns",
                    tag = "dns-out",
                    settings = null,
                    streamSettings = null,
                    mux = null
                )
            )
        }
    }

    /**
     * In the root mode the whole device's traffic (incl. raw DNS) is funneled
     * into the core's SOCKS inbound, exactly like the VPN+hev path. Hijack port-53 to the
     * core's DNS module so queries are resolved via the configured resolver through the
     * proxy instead of leaking to (or being mis-resolved by) the local network resolver.
     * Independent of the local-DNS toggle, which is not exposed for root mode.
     */
    private fun configureRootModeDns(v2rayConfig: V2rayConfig) {
        if (!SettingsManager.isRootMode()) return

        if (v2rayConfig.routing.rules.none { it.outboundTag == "dns-out" && it.port == "53" }) {
            v2rayConfig.routing.rules.add(
                0,
                V2rayConfig.RoutingBean.RulesBean(
                    inboundTag = arrayListOf("socks"),
                    outboundTag = "dns-out",
                    port = "53",
                )
            )
        }
        if (v2rayConfig.outbounds.none { it.protocol == "dns" && it.tag == "dns-out" }) {
            v2rayConfig.outbounds.add(
                V2rayConfig.OutboundBean(
                    protocol = "dns",
                    tag = "dns-out",
                    settings = null,
                    streamSettings = null,
                    mux = null
                )
            )
        }
    }

    /**
     * Remove speed-test runtime sections when the feature is disabled.
     */
    private fun applySpeedDisabled(v2rayConfig: V2rayConfig) {
        if (MmkvManager.decodeSettingsBool(AppConfig.PREF_SPEED_ENABLED) != true) {
            v2rayConfig.stats = null
            v2rayConfig.policy?.system = null
        }
    }

    /*
    /**
     * Configure DNS servers, hosts, and DNS routing rules.
     */
    private fun configureDns(
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: Map<String, String>,
    ) {
        val hosts = mutableMapOf<String, Any>()
        val servers = ArrayList<Any>()

        //remote Dns
        val remoteDns = SettingsManager.getRemoteDnsServers()
        val proxyDomain = (collectUserRuleDomainsByTag(AppConfig.TAG_PROXY) + collectCustomOutboundDomains()).distinct()
        remoteDns.forEach {
            servers.add(it)
        }
        if (proxyDomain.isNotEmpty()) {
            servers.add(
                V2rayConfig.DnsBean.ServersBean(
                    address = remoteDns.first(),
                    domains = proxyDomain,
                )
            )
        }

        // domestic DNS
        val domesticDns = SettingsManager.getDomesticDnsServers()
        val directDomain = collectUserRuleDomainsByTag(AppConfig.TAG_DIRECT)
        val isCnRoutingMode = directDomain.contains(AppConfig.GEOSITE_CN)
        val cnRegionFilter = { domain: String ->
            domain.startsWith("geosite:") && (domain.endsWith("-cn") || domain.endsWith("@cn"))
                    || domain == AppConfig.GEOSITE_CN
        }
        val finalDirectDomain = if (isCnRoutingMode) directDomain.filterNot {
            cnRegionFilter(it)
        } else directDomain
        val domesticDnsTags = mutableListOf<String>()
        domesticDns.forEachIndexed { index, element ->
            val tag = AppConfig.TAG_DOMESTIC_DNS + index
            servers.add(
                V2rayConfig.DnsBean.ServersBean(
                    address = element,
                    domains = finalDirectDomain,
                    skipFallback = true,
                    tag = tag
                )
            )
            domesticDnsTags.add(tag)
        }
        if (isCnRoutingMode) {
            val geoipCn = arrayListOf(AppConfig.GEOIP_CN)
            val cnRegionDomain = directDomain.filter { cnRegionFilter(it) }
            domesticDns.forEachIndexed { index, element ->
                val geositeCnDnsTag = AppConfig.TAG_DOMESTIC_DNS + index + "_cn_expect"
                servers.add(
                    V2rayConfig.DnsBean.ServersBean(
                        address = element,
                        domains = cnRegionDomain,
                        expectIPs = geoipCn,
                        skipFallback = true,
                        tag = geositeCnDnsTag
                    )
                )
                domesticDnsTags.add(geositeCnDnsTag)
            }
        }

        //block dns
        val blkDomain = collectUserRuleDomainsByTag(AppConfig.TAG_BLOCKED)
        if (blkDomain.isNotEmpty()) {
            hosts.putAll(blkDomain.map { it to AppConfig.LOOPBACK })
        }

        // hardcode googleapi rule to fix play store problems
        hosts[AppConfig.GOOGLEAPIS_CN_DOMAIN] = AppConfig.GOOGLEAPIS_COM_DOMAIN

        // hardcode popular Android Private DNS rule to fix localhost DNS problem
        hosts[AppConfig.DNS_ALIDNS_DOMAIN] = AppConfig.DNS_ALIDNS_ADDRESSES
        hosts[AppConfig.DNS_CISCO_SSE_DOMAIN] = AppConfig.DNS_CISCO_SSE_ADDRESSES
        hosts[AppConfig.DNS_CISCO_UMBRELLA_DOMAIN] = AppConfig.DNS_CISCO_UMBRELLA_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_ONE_DOMAIN] = AppConfig.DNS_CLOUDFLARE_ONE_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_ONEDOT_DNS_DOMAIN] = AppConfig.DNS_CLOUDFLARE_ONEDOT_DNS_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_DNS_COM_DOMAIN] = AppConfig.DNS_CLOUDFLARE_DNS_COM_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_DNS_DOMAIN] = AppConfig.DNS_CLOUDFLARE_DNS_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_WARP_DOMAIN] = AppConfig.DNS_CLOUDFLARE_WARP_ADDRESSES
        hosts[AppConfig.DNS_DNSPOD_DOH_DOMAIN] = AppConfig.DNS_DNSPOD_DOH_ADDRESSES
        hosts[AppConfig.DNS_DNSPOD_DOT_DOMAIN] = AppConfig.DNS_DNSPOD_DOT_ADDRESSES
        hosts[AppConfig.DNS_GOOGLE_DOMAIN] = AppConfig.DNS_GOOGLE_ADDRESSES
        hosts[AppConfig.DNS_QUAD9_DOMAIN] = AppConfig.DNS_QUAD9_ADDRESSES
        hosts[AppConfig.DNS_SB_DOMAIN] = AppConfig.DNS_SB_ADDRESSES
        hosts[AppConfig.DNS_YANDEX_DOMAIN] = AppConfig.DNS_YANDEX_ADDRESSES

        //User DNS hosts
        val userHosts = MmkvManager.decodeSettingsString(AppConfig.PREF_DNS_HOSTS)
        if (userHosts.isNotNullEmpty()) {
            val userHostsMap = userHosts?.split(",")
                ?.filter { it.isNotEmpty() }
                ?.filter { it.contains(":") }
                ?.associate { it.split(":").let { (k, v) -> k to v } }
            if (userHostsMap != null) {
                hosts.putAll(userHostsMap)
            }
        }

        // DNS dns
        v2rayConfig.dns = V2rayConfig.DnsBean(
            servers = servers,
            hosts = hosts,
            tag = AppConfig.TAG_DNS,
            enableParallelQuery = if ((domesticDns.size + remoteDns.size) > 2) true else null
        )

        // DNS routing
        v2rayConfig.routing.rules.add(
            V2rayConfig.RoutingBean.RulesBean(
                outboundTag = AppConfig.TAG_DIRECT,
                inboundTag = domesticDnsTags,
                domain = null
            )
        )
        val dnsProxyBalancerTag = policyGroupBalancerTags[AppConfig.TAG_PROXY]
        if (dnsProxyBalancerTag != null) {
            v2rayConfig.routing.rules.add(
                V2rayConfig.RoutingBean.RulesBean(
                    balancerTag = dnsProxyBalancerTag,
                    inboundTag = arrayListOf(AppConfig.TAG_DNS),
                    domain = null
                )
            )
        } else {
            v2rayConfig.routing.rules.add(
                V2rayConfig.RoutingBean.RulesBean(
                    outboundTag = AppConfig.TAG_PROXY,
                    inboundTag = arrayListOf(AppConfig.TAG_DNS),
                    domain = null
                )
            )
        }
    }
    */

    /**
     * Configure DNS servers, hosts, and DNS routing rules.
     */
    private fun configureDns(
        configContext: CoreConfigContext,
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: Map<String, String>,
    ) {
        val servers = ArrayList<Any>()
        val remoteDns = SettingsManager.getRemoteDnsServers()
        val domesticDns = SettingsManager.getDomesticDnsServers()

        val hosts = buildDnsHostsFromRoutingRules(configContext)
        val cnDomesticDnsTags = buildDnsCnModeFromRoutingRules(configContext, servers, domesticDns)
        val domesticDnsTags = buildDnsFromRoutingRules(
            configContext = configContext,
            servers = servers,
            remoteDns = remoteDns,
            domesticDns = domesticDns
        )
        domesticDnsTags.addAll(cnDomesticDnsTags)

        addSmartDnsServers(servers)

        remoteDns.forEach { servers.add(it) }

        v2rayConfig.dns = V2rayConfig.DnsBean(
            servers = servers,
            hosts = hosts,
            tag = AppConfig.TAG_DNS,
            enableParallelQuery = if ((domesticDns.size + remoteDns.size) > 2) true else null
        )

        if (domesticDnsTags.isNotEmpty()) {
            v2rayConfig.routing.rules.add(
                V2rayConfig.RoutingBean.RulesBean(
                    outboundTag = AppConfig.TAG_DIRECT,
                    inboundTag = ArrayList(domesticDnsTags),
                    domain = null
                )
            )
        }

        val dnsProxyBalancerTag = policyGroupBalancerTags[AppConfig.TAG_PROXY]
        if (dnsProxyBalancerTag != null) {
            v2rayConfig.routing.rules.add(
                V2rayConfig.RoutingBean.RulesBean(
                    balancerTag = dnsProxyBalancerTag,
                    inboundTag = arrayListOf(AppConfig.TAG_DNS),
                    domain = null
                )
            )
        } else {
            v2rayConfig.routing.rules.add(
                V2rayConfig.RoutingBean.RulesBean(
                    outboundTag = AppConfig.TAG_PROXY,
                    inboundTag = arrayListOf(AppConfig.TAG_DNS),
                    domain = null
                )
            )
        }
    }

    /**
     * Smart-DNS: AI services (ChatGPT / Gemini / Claude) and Russian domains are resolved
     * through dedicated DoH resolvers so they open from a Russian exit without changing IP.
     */
    private fun addSmartDnsServers(servers: ArrayList<Any>) {
        servers.add(
            V2rayConfig.DnsBean.ServersBean(
                address = AppConfig.SMART_DNS_RU,
                domains = ArrayList(AppConfig.SMART_DNS_RU_DOMAINS),
                skipFallback = true,
                queryStrategy = "UseIPv4",
            )
        )
        AppConfig.SMART_DNS_AI_SERVERS.forEach { address ->
            servers.add(
                V2rayConfig.DnsBean.ServersBean(
                    address = address,
                    domains = ArrayList(AppConfig.SMART_DNS_AI_DOMAINS),
                    skipFallback = true,
                    queryStrategy = "UseIPv4",
                )
            )
        }
    }

    private fun buildDnsHostsFromRoutingRules(configContext: CoreConfigContext): MutableMap<String, Any> {        val hosts = mutableMapOf<String, Any>()

        val blockDomains = configContext.routingDomainRules
            .asSequence()
            .filter { it.outboundTag == AppConfig.TAG_BLOCKED }
            .flatMap { it.domain.asSequence() }
            .toList()
        if (blockDomains.isNotEmpty()) {
            hosts.putAll(blockDomains.map { it to AppConfig.LOOPBACK })
        }

        hosts[AppConfig.GOOGLEAPIS_CN_DOMAIN] = AppConfig.GOOGLEAPIS_COM_DOMAIN
        hosts[AppConfig.DNS_ALIDNS_DOMAIN] = AppConfig.DNS_ALIDNS_ADDRESSES
        hosts[AppConfig.DNS_CISCO_SSE_DOMAIN] = AppConfig.DNS_CISCO_SSE_ADDRESSES
        hosts[AppConfig.DNS_CISCO_UMBRELLA_DOMAIN] = AppConfig.DNS_CISCO_UMBRELLA_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_ONE_DOMAIN] = AppConfig.DNS_CLOUDFLARE_ONE_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_ONEDOT_DNS_DOMAIN] = AppConfig.DNS_CLOUDFLARE_ONEDOT_DNS_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_DNS_COM_DOMAIN] = AppConfig.DNS_CLOUDFLARE_DNS_COM_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_DNS_DOMAIN] = AppConfig.DNS_CLOUDFLARE_DNS_ADDRESSES
        hosts[AppConfig.DNS_CLOUDFLARE_WARP_DOMAIN] = AppConfig.DNS_CLOUDFLARE_WARP_ADDRESSES
        hosts[AppConfig.DNS_DNSPOD_DOH_DOMAIN] = AppConfig.DNS_DNSPOD_DOH_ADDRESSES
        hosts[AppConfig.DNS_DNSPOD_DOT_DOMAIN] = AppConfig.DNS_DNSPOD_DOT_ADDRESSES
        hosts[AppConfig.DNS_GOOGLE_DOMAIN] = AppConfig.DNS_GOOGLE_ADDRESSES
        hosts[AppConfig.DNS_QUAD9_DOMAIN] = AppConfig.DNS_QUAD9_ADDRESSES
        hosts[AppConfig.DNS_SB_DOMAIN] = AppConfig.DNS_SB_ADDRESSES
        hosts[AppConfig.DNS_YANDEX_DOMAIN] = AppConfig.DNS_YANDEX_ADDRESSES

        val userHosts = MmkvManager.decodeSettingsString(AppConfig.PREF_DNS_HOSTS)
        if (userHosts.isNotNullEmpty()) {
            val userHostsMap = userHosts?.split(",").orEmpty()
                .filter { it.isNotBlank() && it.contains(":") }
                .associate {
                    // Use limit = 2 to split only at the first colon.
                    // This ensures that IPv6 addresses (which contain multiple colons)
                    // are preserved entirely in the second part.
                    val parts = it.split(":", limit = 2)
                    parts[0].trim() to parts[1].trim()
                }
            hosts.putAll(userHostsMap)
        }

        return hosts
    }

    private fun buildDnsCnModeFromRoutingRules(configContext: CoreConfigContext, servers: ArrayList<Any>, domesticDns: List<String>): List<String> {
        val cnRegionFilter = { domain: String ->
            domain.startsWith("geosite:") && (domain.endsWith("-cn") || domain.endsWith("@cn"))
                    || domain == AppConfig.GEOSITE_CN
        }
        val isCnRoutingMode = configContext.routingDomainRules
            .asSequence()
            .filter { it.outboundTag == AppConfig.TAG_DIRECT }
            .flatMap { it.domain.asSequence() }
            .any { it == AppConfig.GEOSITE_CN }

        if (!isCnRoutingMode) {
            return emptyList()
        }

        val geoipCn = arrayListOf(AppConfig.GEOIP_CN)
        val cnDomains = configContext.routingDomainRules
            .asSequence()
            .filter { it.outboundTag == AppConfig.TAG_DIRECT }
            .flatMap { it.domain.asSequence() }
            .filter { cnRegionFilter(it) }
            .toList()
        if (cnDomains.isEmpty()) {
            return emptyList()
        }

        val cnDomesticDnsTags = mutableListOf<String>()
        domesticDns.forEachIndexed { index, address ->
            val cnDomesticDnsTag = "${AppConfig.TAG_DOMESTIC_DNS}_cn_expect_${index}"
            servers.add(
                V2rayConfig.DnsBean.ServersBean(
                    address = address,
                    domains = cnDomains,
                    expectIPs = geoipCn,
                    skipFallback = true,
                    tag = cnDomesticDnsTag
                )
            )
            cnDomesticDnsTags.add(cnDomesticDnsTag)
        }
        return cnDomesticDnsTags
    }

    private fun buildDnsFromRoutingRules(
        configContext: CoreConfigContext,
        servers: ArrayList<Any>,
        remoteDns: List<String>,
        domesticDns: List<String>,
    ): MutableList<String> {
        val domesticDnsTags = mutableListOf<String>()
        configContext.routingDomainRules.forEachIndexed { ruleIndex, rule ->
            when (rule.outboundTag) {
                AppConfig.TAG_DIRECT -> {
                    domesticDns.forEachIndexed { dnsIndex, address ->
                        val tag = "${AppConfig.TAG_DOMESTIC_DNS}_${ruleIndex}_$dnsIndex"
                        servers.add(
                            V2rayConfig.DnsBean.ServersBean(
                                address = address,
                                domains = rule.domain,
                                skipFallback = true,
                                finalQuery = if (dnsIndex == domesticDns.lastIndex) true else null,
                                tag = tag
                            )
                        )
                        domesticDnsTags.add(tag)
                    }
                }

                AppConfig.TAG_BLOCKED -> Unit
                else -> {
                    remoteDns.forEachIndexed { index, address ->
                        servers.add(
                            V2rayConfig.DnsBean.ServersBean(
                                address = address,
                                domains = rule.domain,
                                finalQuery = if (index == remoteDns.lastIndex) true else null
                            )
                        )
                    }
                }
            }
        }
        return domesticDnsTags
    }

    //endregion


    //region outbound related functions


    /**
     * Resolve outbound domains to IPs and write resolved hosts to DNS map.
     */
    private fun resolveOutboundDomainsToHosts(v2rayConfig: V2rayConfig) {
        if (MmkvManager.decodeSettingsString(AppConfig.PREF_OUTBOUND_DOMAIN_RESOLVE_METHOD, AppConfig.DEFAULT_OUTBOUND_DOMAIN_RESOLVE_METHOD) != "1") {
            return
        }

        val proxyOutboundList = v2rayConfig.getAllProxyOutbound()
        val dns = v2rayConfig.dns ?: return
        val newHosts = dns.hosts?.toMutableMap() ?: mutableMapOf()
        val preferIpv6 = MmkvManager.decodeSettingsBool(AppConfig.PREF_PREFER_IPV6) == true

        for (item in proxyOutboundList) {
            val domain = item.getServerAddress()
            if (domain.isNullOrEmpty()) {
                continue
            }

            if (newHosts.containsKey(domain)) {
                item.ensureSockopt().domainStrategy = "UseIP"
                item.ensureSockopt().happyEyeballs = V2rayConfig.OutboundBean.StreamSettingsBean.HappyEyeballsBean(
                    prioritizeIPv6 = preferIpv6,
                    interleave = 2
                )
                continue
            }

            val resolvedIps = HttpUtil.resolveHostToIP(domain, preferIpv6)
            if (resolvedIps.isNullOrEmpty()) {
                continue
            }

            item.ensureSockopt().domainStrategy = "UseIP"
            item.ensureSockopt().happyEyeballs = V2rayConfig.OutboundBean.StreamSettingsBean.HappyEyeballsBean(
                prioritizeIPv6 = preferIpv6,
                interleave = 2
            )
            newHosts[domain] = if (resolvedIps.size == 1) {
                resolvedIps[0]
            } else {
                resolvedIps
            }
        }

        dns.hosts = newHosts
    }

    /**
     * Convert one profile object into one outbound object.
     */
    private fun convertProfile2Outbound(
        entry: ProfileEntry,
    ): V2rayConfig.OutboundBean? {
        if (entry.profile.configType == EConfigType.CUSTOM_OUTBOUND) {
            MmkvManager.decodeServerRaw(entry.guid)?.let {
                return JsonUtil.fromJsonSafe(it, V2rayConfig.OutboundBean::class.java)
            }
            return null

        }
        return CoreOutboundBuilder.convert(entry.profile)
    }

    private fun convertProfile2Outbounds(entry: ProfileEntry): List<V2rayConfig.OutboundBean> {
        val main = convertProfile2Outbound(entry) ?: return emptyList()
        val companions = mutableListOf<V2rayConfig.OutboundBean>()
        CoreOutboundBuilder.buildWarpNoiseOutbound(entry.profile)?.let { companions.add(it) }
        return listOf(main) + companions
    }

    //endregion


    //region routing related functions


    /**
     * Merge probe settings from all balancer strategies into the runtime config.
     */
    private fun applyObservability(v2rayConfig: V2rayConfig, strategies: List<BalancerStrategy>) {
        val allObsSelectors = strategies
            .mapNotNull { it.observatory?.subjectSelector }
            .flatten()
            .distinct()
        val obsTemplate = strategies.firstNotNullOfOrNull { it.observatory }
        if (obsTemplate != null && allObsSelectors.isNotEmpty()) {
            v2rayConfig.observatory = V2rayConfig.ObservatoryObject(
                subjectSelector = allObsSelectors,
                probeUrl = obsTemplate.probeUrl,
                probeInterval = obsTemplate.probeInterval,
                enableConcurrency = obsTemplate.enableConcurrency
            )
        }

        val allBurstSelectors = strategies
            .mapNotNull { it.burstObservatory?.subjectSelector }
            .flatten()
            .distinct()
        val burstTemplate = strategies.firstNotNullOfOrNull { it.burstObservatory }
        if (burstTemplate != null && allBurstSelectors.isNotEmpty()) {
            v2rayConfig.burstObservatory = V2rayConfig.BurstObservatoryObject(
                subjectSelector = allBurstSelectors,
                pingConfig = burstTemplate.pingConfig
            )
        }
    }

    /**
     * Configure routing domain strategy and append enabled user rules.
     */
    private fun configureRouting(
        configContext: CoreConfigContext,
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: Map<String, String>
    ) {

        v2rayConfig.routing.domainStrategy =
            MmkvManager.decodeSettingsString(AppConfig.PREF_ROUTING_DOMAIN_STRATEGY)
                ?: "AsIs"

        val rulesetItems = MmkvManager.decodeRoutingRulesets()
        rulesetItems?.forEach { key ->
            appendRoutingUserRule(configContext, key, v2rayConfig, policyGroupBalancerTags)
        }
    }

    /**
     * Convert one rule item and append it to routing rules.
     */
    private fun appendRoutingUserRule(
        configContext: CoreConfigContext,
        item: RulesetItem?,
        v2rayConfig: V2rayConfig,
        policyGroupBalancerTags: Map<String, String>
    ) {
        val context = configContext.context
        if (item == null || !item.enabled) {
            return
        }

        val rule = JsonUtil.fromJson(JsonUtil.toJson(item), V2rayConfig.RoutingBean.RulesBean::class.java) ?: return

        // Replace specific geoip rules with ext versions
        rule.ip?.let { ipList ->
            val updatedIpList = ArrayList<String>()
            ipList.forEach { ip ->
                when (ip) {
                    AppConfig.GEOIP_CN -> updatedIpList.add("ext:${AppConfig.GEOIP_ONLY_CN_PRIVATE_DAT}:cn")
                    AppConfig.GEOIP_PRIVATE -> updatedIpList.add("ext:${AppConfig.GEOIP_ONLY_CN_PRIVATE_DAT}:private")
                    else -> updatedIpList.add(ip)
                }
            }
            rule.ip = updatedIpList
        }

        if (SettingsManager.canUseProcessRouting()) {
            // Convert process package names to UIDs
            rule.process?.let { processList ->
                if (processList.isNotEmpty()) {
                    val uids = PackageUidResolver.packageNamesToUids(context, processList)
                    rule.process = uids.ifEmpty { null }
                }
            }
        } else {
            rule.process = null
        }

        val outboundTag = rule.outboundTag

        // Route rules targeting a custom policy-group tag should hit its balancer.
        policyGroupBalancerTags[outboundTag]?.let { balancerTag ->
            rule.outboundTag = null
            rule.balancerTag = balancerTag
        }

        // If the outbound tag is a custom one that failed to inject, fall back to proxy
        if (!outboundTag.isNullOrBlank()
            && outboundTag !in policyGroupBalancerTags
            && outboundTag !in AppConfig.BUILTIN_OUTBOUND_TAGS
            && v2rayConfig.outbounds.none { it.tag == outboundTag }
        ) {
            LogUtil.w(AppConfig.TAG, "Outbound tag '$outboundTag' not found, falling back to '${AppConfig.TAG_PROXY}'")
            rule.outboundTag = AppConfig.TAG_PROXY
        }

        v2rayConfig.routing.rules.add(rule)
    }


    /**
     * Build balancer and probe settings from one policy-group strategy value.
     */
    private fun buildBalancerStrategy(
        strategyType: BalancerStrategyType,
        selector: List<String>,
        balancerTag: String = AppConfig.TAG_BALANCER,
        fallbackTag: String? = null,
    ): BalancerStrategy {
        val probeUrl = MmkvManager.decodeSettingsString(AppConfig.PREF_DELAY_TEST_URL) ?: AppConfig.DELAY_TEST_URL
        val leastPingInterval = decodeObservatoryDuration(AppConfig.PREF_OBSERVATORY_LEAST_PING_INTERVAL, AppConfig.OBSERVATORY_LEAST_PING_INTERVAL)
        val leastLoadInterval = decodeObservatoryDuration(AppConfig.PREF_OBSERVATORY_LEAST_LOAD_INTERVAL, AppConfig.OBSERVATORY_LEAST_LOAD_INTERVAL)
        val leastLoadMethod = MmkvManager.decodeSettingsString(AppConfig.PREF_OBSERVATORY_LEAST_LOAD_METHOD, AppConfig.OBSERVATORY_LEAST_LOAD_METHOD)
        val leastLoadSampling = decodeObservatorySampling()
        val leastLoadTimeout = decodeObservatoryDuration(AppConfig.PREF_OBSERVATORY_LEAST_LOAD_TIMEOUT, AppConfig.OBSERVATORY_LEAST_LOAD_TIMEOUT)
        val balancer = V2rayConfig.RoutingBean.BalancerBean(
            tag = balancerTag,
            selector = selector,
            fallbackTag = fallbackTag,
            strategy = V2rayConfig.RoutingBean.StrategyObject(type = strategyType.policyGroupType)
        )
        val observatory = if (shouldUseStandardObservatory(strategyType, fallbackTag)) {
            V2rayConfig.ObservatoryObject(
                subjectSelector = selector,
                probeUrl = probeUrl,
                probeInterval = leastPingInterval,
                enableConcurrency = true
            )
        } else null
        val burstObservatory = if (strategyType.requiresBurstObservatory) {
            V2rayConfig.BurstObservatoryObject(
                subjectSelector = selector,
                pingConfig = V2rayConfig.BurstObservatoryObject.PingConfigObject(
                    destination = probeUrl,
                    httpMethod = leastLoadMethod,
                    interval = leastLoadInterval,
                    sampling = leastLoadSampling,
                    timeout = leastLoadTimeout
                )
            )
        } else null
        return BalancerStrategy(balancer, observatory, burstObservatory)
    }

    private fun decodeObservatoryDuration(key: String, default: String): String {
        val value = MmkvManager.decodeSettingsString(key)?.trim()
        return if (!value.isNullOrEmpty() && AppConfig.OBSERVATORY_DURATION_PATTERN.matches(value)) {
            value
        } else {
            default
        }
    }

    private fun decodeObservatorySampling(): Int {
        return MmkvManager.decodeSettingsString(AppConfig.PREF_OBSERVATORY_LEAST_LOAD_SAMPLING)
            ?.trim()
            ?.toIntOrNull()
            ?.takeIf { it > 0 }
            ?: AppConfig.OBSERVATORY_LEAST_LOAD_SAMPLING.toInt()
    }

    /**
     * Carry balancer data plus optional probe settings for later merge.
     */
    private data class BalancerStrategy(
        val balancer: V2rayConfig.RoutingBean.BalancerBean,
        val observatory: V2rayConfig.ObservatoryObject? = null,
        val burstObservatory: V2rayConfig.BurstObservatoryObject? = null,
    )

    //endregion
}
