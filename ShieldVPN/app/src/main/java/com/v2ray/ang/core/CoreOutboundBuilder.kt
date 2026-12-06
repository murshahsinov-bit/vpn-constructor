package com.v2ray.ang.core

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.V2rayConfig.OutboundBean
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.enums.NetworkType
import com.v2ray.ang.extension.isNotNullEmpty
import com.v2ray.ang.extension.nullIfBlank
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.util.HttpUtil
import com.v2ray.ang.util.JsonUtil
import com.v2ray.ang.util.LogUtil
import com.v2ray.ang.util.Utils

/**
 * Centralizes ProfileItem -> OutboundBean conversion.
 * Most protocol builders mirror the previous *Fmt.toOutbound behavior.
 */
object CoreOutboundBuilder {

    private const val WARP_NOISE_TAG = "warp-noise-out"
    private const val WARP_PUBLIC_KEY = "bmXOC+F1FxEMF9dyiK2H5/1SUtzH0JuVo51h2wPfgyo="
    // QUIC Initial masking packet (awg-to-xray-warp donor profile, public transport mask).
    private const val WARP_QUIC_I1_HEX =
        "c3000000011453938af68bd38eab27e591ade12660ec03b5fd0f000044c686b0b15be5067300519f37e0010ee1e07d0f3099c977d529765fa8700d59c6820d8bd206e080342a876384b0ad79f81377104fa7a885fcd71ec4b21d77d8a5881b602f0492a26fd2f535055e657cb56e927a2a4a5ae06428d1a465e84d835a71633ce8eb6d01628ef311a28bebcd0078966ad96bd25102354da440cb8cd6eb82b064412b446d653560b7884de2fc56cfffba8999735c49fdd47fa16d605c08595a755ad30d8f327ed8824ff49e9ec84034eed4108371f9825f513bfb133f2bfd98acaf82fc0628239efca5f5fbfb2f95ae0b3e635662c73d2b05f99b601694144f70ace45d98cdb5dd9999221f1c191ccaf26b0373ae1da20de2469c68d129a3e01445d0ac008b4a1802c5c3c967b8fdddec34c5c58624ba246c0aebc6ee6c300a73d13c752f73b8ea9dcdb53d1dbafb252e0e0f757e61366a511b84246701590f12195468799cffe6e3a3a9e00b3e2cfd5ee1bdf0779739da46fef1dad4e5fa02f4e09019eec210a0644e80fafe6848fc62a18b11984ca1b04b43ac2c77ab21f6a1049f6f2cd8ac204e1bb1392e62a11fe793136cb70e0f8e37ddf82e834e4e908ae9dabd0de82e5f4f8e5ef93361fd5c5e271532247a4d0d43b2fc7bbb9ac396b7852009f1d1999428baf84a0cd1845b428e20ebfc6a91330c38bde02d409f8e634010e0353a8480cedd373e90c93df839f32f949a6ae162d9d7a1bfd0bb5adf48be785f6215d3731bc7a00a12e3565dac891f47331fb84cb514652162aa47ff2e0f5a590c96c7233330c7deefd1f6e9d176d33d1b44609a15289a916f3b14c641b1c9c816709dbf38d9a8e7b15ed13d3700e8e4b216b1efb23312f18c2792cce98e8bcff42624cef8cc14fc08a017d4bf29110e299acc5d8a6a7ff35ede6843d1fc8923ea3ad60e4baa0ee49a3f532d2647402eae3cec54161c638f8a352685d12296c336d1e20440f53dcadc8643748922366bfd3dea5503fc191306f90eadda7201d961e1df11fbc45c06ce4d593c4bb4b9e35efb7be44fb0fafbe3a3b58c10d0c1f79427cd20bce344cf007b55f25feb118b4873602fe691a1f429f74cfff29bc1af8469fb90b1ba1d8c459e4c407bef07d3881465c51c3d40b1d6a777e6f96fd6d7e9b394d9fa11ec1f2fcc9844f02a10372f7e14df44698d661f3c357994e00e56da36c48357c632cfe1e522d12793d0a4f6b832cd13ad6331b9508f4bca9367f91202103afd1f64d230eb009774b9b1ca6baa25ed6f7d311988ee784729d96ed518ea9fc17cd6f658ee68978c3f32ab4ac7c1278d48642df25affa28079c91202d2ed849acd98118e522aca9e9c680463e428fbc448f14937074b49f7689b104cdb574b14df8389a02473db64e517db77b0a36e7e67cee7296416cd13f6317997b9d026bb0881dbb608587966f7ed55790ddf99e734265fc198c5cbb8c619a007806cf074953759414ab20062e5939fbd786994d3b66dc1efc2f7108fd03ad231d6b7a121e490be970ce8b2b38663099f711d5fc4b16b07630c3fcf3632348e84440f63e4db431900a949257f3c556454d65a9d91b7229e01c4f0d8dc1c1732d3a3c525d0cbd94af498f36f913ac9e2ac0116862aea630960f62dd7874ed501dd22cc92ddaf5328729d319b55299fb7d575fe573fafb7c0110bc60726e0014e4ba241201b378e65970698ee32fa5901da423a1fe7f3b4cfb1171d8154b8c8e6c40d"

    /** Dispatches a profile to protocol-specific outbound builder. */
    fun convert(profileItem: ProfileItem): OutboundBean? {
        val outbound = when (profileItem.configType) {
            EConfigType.VMESS -> toOutboundVmess(profileItem)
            EConfigType.SHADOWSOCKS -> toOutboundShadowsocks(profileItem)
            EConfigType.SOCKS -> toOutboundSocks(profileItem)
            EConfigType.VLESS -> toOutboundVless(profileItem)
            EConfigType.TROJAN -> toOutboundTrojan(profileItem)
            EConfigType.WIREGUARD -> toOutboundWireguard(profileItem)
            EConfigType.HYSTERIA2 -> toOutboundHysteria2(profileItem)
            EConfigType.MASQUE -> toOutboundMasque(profileItem)
            EConfigType.HTTP -> toOutboundHttp(profileItem)
            else -> null
        }

        outbound ?: return null
        val ret = updateOutboundWithGlobalSettings(outbound)
        if (!ret) return null
        applyWarpObfuscation(profileItem, outbound)
        return outbound
    }

    fun buildWarpNoiseOutbound(profileItem: ProfileItem): OutboundBean? {
        if (!isWarpProfile(profileItem)) return null
        return OutboundBean(
            tag = WARP_NOISE_TAG,
            protocol = "freedom",
            settings = OutboundBean.OutSettingsBean(
                domainStrategy = "AsIs",
                noises = listOf(
                    OutboundBean.OutSettingsBean.NoiseBean(type = "hex", packet = WARP_QUIC_I1_HEX, delay = "1-2"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3"),
                    OutboundBean.OutSettingsBean.NoiseBean(type = "rand", packet = "23-911", delay = "1-3")
                )
            )
        )
    }

    internal fun isWarpProfile(profileItem: ProfileItem): Boolean {
        if (profileItem.configType != EConfigType.WIREGUARD) return false
        val endpointHost = profileItem.server?.lowercase().orEmpty()
        if (endpointHost.contains("cloudflareclient.com")) return true
        if (profileItem.publicKey?.trim() == WARP_PUBLIC_KEY) return true
        return endpointHost.startsWith("162.159.192.") ||
            endpointHost.startsWith("162.159.193.") ||
            endpointHost.startsWith("188.114.96.") ||
            endpointHost.startsWith("188.114.97.") ||
            endpointHost.startsWith("162.159.195.") ||
            endpointHost.startsWith("162.159.204.")
    }

    internal fun applyWarpObfuscation(profileItem: ProfileItem, outbound: OutboundBean) {
        if (!isWarpProfile(profileItem)) return
        val sockopt = outbound.ensureSockopt()
        sockopt.dialerProxy = WARP_NOISE_TAG
    }

    /** Applies global outbound options (mux, protocol-specific tweaks, etc.). */
    private fun updateOutboundWithGlobalSettings(outbound: OutboundBean): Boolean {
        try {
            var muxEnabled = MmkvManager.decodeSettingsBool(AppConfig.PREF_MUX_ENABLED, false)
            val protocol = outbound.protocol
            if (protocol.equals(EConfigType.SHADOWSOCKS.name, true)
                || protocol.equals(EConfigType.SOCKS.name, true)
                || protocol.equals(EConfigType.HTTP.name, true)
                || protocol.equals(EConfigType.TROJAN.name, true)
                || protocol.equals(EConfigType.WIREGUARD.name, true)
                || protocol.equals(EConfigType.HYSTERIA2.name, true)
                || protocol.equals(EConfigType.HYSTERIA.name, true)
                || protocol.equals(EConfigType.MASQUE.name, true)
                || protocol.equals("freedom", true)
            ) {
                muxEnabled = false
            } else if (outbound.streamSettings?.network == NetworkType.XHTTP.type) {
                muxEnabled = false
            }

            if (muxEnabled) {
                outbound.mux?.enabled = true
                outbound.mux?.concurrency = MmkvManager.decodeSettingsString(AppConfig.PREF_MUX_CONCURRENCY, "8").orEmpty().toInt()
                outbound.mux?.xudpConcurrency = MmkvManager.decodeSettingsString(AppConfig.PREF_MUX_XUDP_CONCURRENCY, AppConfig.DEFAULT_MUX_XUDP_CONCURRENCY).orEmpty().toInt()
                outbound.mux?.xudpProxyUDP443 = MmkvManager.decodeSettingsString(AppConfig.PREF_MUX_XUDP_QUIC, "reject")
                if (protocol.equals(EConfigType.VLESS.name, true) && outbound.settings?.flow?.isNotEmpty() == true) {
                    outbound.mux?.concurrency = -1
                }
            } else {
                outbound.mux?.enabled = false
                outbound.mux?.concurrency = -1
            }

            val sockopt = outbound.ensureSockopt()
            if (sockopt.tcpKeepAliveIdle == null || sockopt.tcpKeepAliveIdle == 0) {
                sockopt.tcpKeepAliveIdle = 30
            }
            if (sockopt.tcpKeepAliveInterval == null || sockopt.tcpKeepAliveInterval == 0) {
                sockopt.tcpKeepAliveInterval = 30
            }

        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to update outbound with global settings", e)
            return false
        }
        return true
    }

    /** Creates an initial outbound template for a protocol type. */
    fun createInitOutbound(configType: EConfigType): OutboundBean? {
        return when (configType) {
            EConfigType.VMESS,
            EConfigType.VLESS,
            EConfigType.SHADOWSOCKS,
            EConfigType.SOCKS,
            EConfigType.HTTP,
            EConfigType.MASQUE,
            EConfigType.TROJAN -> OutboundBean(
                protocol = configType.name.lowercase(),
                settings = OutboundBean.OutSettingsBean(),
                streamSettings = OutboundBean.StreamSettingsBean()
            )

            EConfigType.WIREGUARD -> OutboundBean(
                protocol = configType.name.lowercase(),
                settings = OutboundBean.OutSettingsBean(
                    secretKey = "",
                    peers = listOf(OutboundBean.OutSettingsBean.WireGuardBean())
                )
            )

            EConfigType.HYSTERIA,
            EConfigType.HYSTERIA2 -> OutboundBean(
                protocol = EConfigType.HYSTERIA.name.lowercase(),
                settings = OutboundBean.OutSettingsBean(),
                streamSettings = OutboundBean.StreamSettingsBean()
            )

            else -> null
        }
    }

    // ── Per-protocol builders — implementations are identical to each *Fmt.toOutbound ──

    private fun toOutboundVmess(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.VMESS)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.id = profileItem.password.orEmpty()
            settings.security = profileItem.method
            settings.level = AppConfig.DEFAULT_LEVEL
        }

        val sni = outboundBean?.streamSettings?.let {
            populateTransportSettings(it, profileItem)
        }

        outboundBean?.streamSettings?.let {
            populateTlsSettings(it, profileItem, sni)
        }

        return outboundBean
    }

    private fun toOutboundVless(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.VLESS)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.id = profileItem.password.orEmpty()
            settings.encryption = profileItem.method
            settings.flow = profileItem.flow
            settings.level = AppConfig.DEFAULT_LEVEL
        }

        val sni = outboundBean?.streamSettings?.let {
            populateTransportSettings(it, profileItem)
        }

        outboundBean?.streamSettings?.let {
            populateTlsSettings(it, profileItem, sni)
        }

        return outboundBean
    }

    private fun toOutboundShadowsocks(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.SHADOWSOCKS)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.password = profileItem.password
            settings.method = profileItem.method
            settings.level = AppConfig.DEFAULT_LEVEL
        }

        val sni = outboundBean?.streamSettings?.let {
            populateTransportSettings(it, profileItem)
        }

        outboundBean?.streamSettings?.let {
            populateTlsSettings(it, profileItem, sni)
        }

        return outboundBean
    }

    private fun toOutboundTrojan(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.TROJAN)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.password = profileItem.password
            settings.flow = profileItem.flow
            settings.level = AppConfig.DEFAULT_LEVEL
        }

        val sni = outboundBean?.streamSettings?.let {
            populateTransportSettings(it, profileItem)
        }

        outboundBean?.streamSettings?.let {
            populateTlsSettings(it, profileItem, sni)
        }

        return outboundBean
    }

    private fun toOutboundSocks(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.SOCKS)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.level = AppConfig.DEFAULT_LEVEL
            if (profileItem.username.isNotNullEmpty()) {
                settings.user = profileItem.username.orEmpty()
                settings.pass = profileItem.password.orEmpty()
            }
        }

        return outboundBean
    }

    private fun toOutboundHttp(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.HTTP)

        outboundBean?.settings?.let { settings ->
            settings.address = getServerAddress(profileItem)
            settings.port = profileItem.serverPort.orEmpty().toInt()
            settings.level = AppConfig.DEFAULT_LEVEL
            if (profileItem.username.isNotNullEmpty()) {
                settings.user = profileItem.username.orEmpty()
                settings.pass = profileItem.password.orEmpty()
            }
        }

        return outboundBean
    }

    private fun toOutboundWireguard(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.WIREGUARD)

        val rawAddresses = profileItem.localAddress
            ?.split(",")
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?.ifEmpty { null }
            ?: listOf(AppConfig.WIREGUARD_LOCAL_ADDRESS_V4, AppConfig.WIREGUARD_LOCAL_ADDRESS_V6)

        val addresses = if (MmkvManager.decodeSettingsBool(AppConfig.PREF_IPV6_ENABLED) == true) {
            rawAddresses
        } else {
            val ipv4Addresses = rawAddresses.filter { !it.contains(":") }
            ipv4Addresses.ifEmpty { listOf(AppConfig.WIREGUARD_LOCAL_ADDRESS_V4) }
        }

        val defaultDns = AppConfig.WIREGUARD_LOCAL_REMOTE_DNS.split(",").map { it.trim() }

        val rawDNS = profileItem.remoteDNS
            ?.split(",")
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?.ifEmpty { null }
            ?: defaultDns

        val remotes = if (MmkvManager.decodeSettingsBool(AppConfig.PREF_IPV6_ENABLED) == true) {
            rawDNS
        } else {
            rawDNS.filter { !it.contains(":") }
                // falling back to the IPv4 entries of the default list
                .ifEmpty { defaultDns.filter { !it.contains(":")} }
        }

        outboundBean?.settings?.let { wireguard ->
            wireguard.secretKey = profileItem.secretKey
            wireguard.address = addresses
            wireguard.port = null
            wireguard.peers?.firstOrNull()?.let { peer ->
                peer.publicKey = profileItem.publicKey.orEmpty()
                peer.preSharedKey = profileItem.preSharedKey?.nullIfBlank()
                peer.endpoint = Utils.getIpv6Address(profileItem.server) + ":${profileItem.serverPort}"
            }
            wireguard.mtu = profileItem.mtu
            wireguard.remoteDNS = remotes
            wireguard.reserved = profileItem.reserved?.takeIf { it.isNotBlank() }?.split(",")?.filter { it.isNotBlank() }?.map { it.trim().toInt() }
        }

        if (!profileItem.finalMask.isNullOrBlank()) {
            outboundBean?.streamSettings = OutboundBean.StreamSettingsBean()
            outboundBean?.streamSettings?.let {
                updateOutboundFinalMask(it, profileItem)
                it.network = null
            }
        }
        return outboundBean
    }

    private fun toOutboundHysteria2(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.HYSTERIA2) ?: return null
        profileItem.network = NetworkType.HYSTERIA.type
        profileItem.alpn = "h3"

        outboundBean.settings?.let { server ->
            server.address = getServerAddress(profileItem)
            server.port = profileItem.serverPort.orEmpty().toInt()
            server.version = 2
        }

        val sni = outboundBean.streamSettings?.let {
            populateTransportSettings(it, profileItem)
        }

        outboundBean.streamSettings?.let {
            populateTlsSettings(it, profileItem, sni)
        }

        return outboundBean
    }

    private fun toOutboundMasque(profileItem: ProfileItem): OutboundBean? {
        val outboundBean = createInitOutbound(EConfigType.MASQUE) ?: return null
        profileItem.network = NetworkType.MASQUE.type
        profileItem.security = AppConfig.TLS
        profileItem.insecure = false
        profileItem.alpn = profileItem.alpn?.trim()?.nullIfBlank() ?: "h3"

        val rawAddresses = profileItem.localAddress
            ?.split(",")
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?.ifEmpty { null }
            ?: listOf(AppConfig.MASQUE_LOCAL_ADDRESS_V4, AppConfig.MASQUE_LOCAL_ADDRESS_V6)

        val addresses = if (MmkvManager.decodeSettingsBool(AppConfig.PREF_IPV6_ENABLED) == true) {
            rawAddresses
        } else {
            val ipv4Addresses = rawAddresses.filter { !it.contains(":") }
            ipv4Addresses.ifEmpty { listOf(AppConfig.MASQUE_LOCAL_ADDRESS_V4) }
        }

        val defaultDns = AppConfig.MASQUE_LOCAL_REMOTE_DNS.split(",").map { it.trim() }

        val rawDNS = profileItem.remoteDNS
            ?.split(",")
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?.ifEmpty { null }
            ?: defaultDns

        val remotes = if (MmkvManager.decodeSettingsBool(AppConfig.PREF_IPV6_ENABLED) == true) {
            rawDNS
        } else {
            rawDNS.filter { !it.contains(":") }
                .ifEmpty { defaultDns.filter { !it.contains(":") } }
        }

        outboundBean.settings?.let { masque ->
            masque.address = getServerAddress(profileItem)
            masque.port = profileItem.serverPort.orEmpty().toInt()
            masque.remoteDNS = remotes
        }

        val warp = if (!profileItem.secretKey.isNullOrBlank() || !profileItem.publicKey.isNullOrBlank()) {
            OutboundBean.StreamSettingsBean.MasqueSettingsBean.WarpBean(
                privateKey = profileItem.secretKey.orEmpty(),
                publicKey = profileItem.publicKey.orEmpty(),
                address = addresses
            )
        } else {
            null
        }
        val sni = outboundBean.streamSettings?.let {
            it.masqueSettings = OutboundBean.StreamSettingsBean.MasqueSettingsBean(
                host = profileItem.host.nullIfBlank(),
                path = profileItem.path.nullIfBlank(),
                warp = warp
            )
            if (!profileItem.headers.isNullOrBlank()) {
                try {
                    val headers = JsonUtil.fromJson(profileItem.headers.orEmpty(), JsonObject::class.java)
                    if (headers == null || headers.entrySet().any { !it.value.isJsonPrimitive || !it.value.asJsonPrimitive.isString }) {
                        LogUtil.e(AppConfig.TAG, "Failed to build MASQUE outbound headers: expected a JSON object with string values")
                        return null
                    }
                    it.masqueSettings?.headers = headers.entrySet().associate { entry -> entry.key to entry.value.asString }
                } catch (_: Exception) {
                    LogUtil.e(AppConfig.TAG, "Failed to build MASQUE outbound headers: invalid JSON")
                    return null
                }
            }
            populateTransportSettings(it, profileItem)
        }

        outboundBean.streamSettings?.let {
            val tlsProfile = profileItem.copy(publicKey = null, fingerPrint = if (profileItem.alpn == "h2") profileItem.fingerPrint else null, echConfigList = null)
            populateTlsSettings(it, tlsProfile, sni)
        }

        return outboundBean
    }

    private fun createTcpHttpRequest(
        host: String?,
        path: String?
    ): OutboundBean.StreamSettingsBean.TcpSettingsBean.HeaderBean.RequestBean {
        val requestString =
            """{"version":"1.1","method":"GET","headers":{"User-Agent":["Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.122 Mobile Safari/537.36"],"Accept-Encoding":["gzip, deflate"],"Connection":["keep-alive"],"Pragma":"no-cache"}}"""
        val request = JsonUtil.fromJson(
            requestString,
            OutboundBean.StreamSettingsBean.TcpSettingsBean.HeaderBean.RequestBean::class.java
        ) ?: OutboundBean.StreamSettingsBean.TcpSettingsBean.HeaderBean.RequestBean()

        val parsedHost = host.orEmpty().split(",").map { it.trim() }.filter { it.isNotEmpty() }
        request.headers.Host = parsedHost.ifEmpty { null }
        request.path = path.orEmpty().split(",").map { it.trim() }.filter { it.isNotEmpty() }.ifEmpty { listOf("/") }
        return request
    }

    /**
     * Configures transport settings for an outbound connection.
     *
     * Sets up protocol-specific transport options based on the profile settings.
     *
     * @param streamSettings The stream settings to configure
     * @param profileItem The profile containing transport configuration
     * @return The Server Name Indication (SNI) value to use, or null if not applicable
     */
    fun populateTransportSettings(streamSettings: OutboundBean.StreamSettingsBean, profileItem: ProfileItem): String? {
        val transport = profileItem.network.orEmpty()
        val headerType = profileItem.headerType
        val host = profileItem.host
        val path = profileItem.path
        val seed = profileItem.seed
//        val quicSecurity = profileItem.quicSecurity
//        val key = profileItem.quicKey
        val mode = profileItem.mode
        val serviceName = profileItem.serviceName
        val authority = profileItem.authority
        val xhttpMode = profileItem.xhttpMode
        val xhttpExtra = profileItem.xhttpExtra
        val finalMask = profileItem.finalMask
        var sni: String? = null
        streamSettings.network = transport.ifEmpty { NetworkType.TCP.type }
        when (streamSettings.network) {
            NetworkType.TCP.type -> {
                val tcpSetting = OutboundBean.StreamSettingsBean.TcpSettingsBean()
                if (headerType == AppConfig.HEADER_TYPE_HTTP) {
                    tcpSetting.header.type = AppConfig.HEADER_TYPE_HTTP
                    val requestObj = createTcpHttpRequest(host, path)
                    tcpSetting.header.request = requestObj
                    sni = requestObj.headers.Host?.getOrNull(0)
                } else {
                    tcpSetting.header.type = "none"
                    sni = host
                }
                streamSettings.tcpSettings = tcpSetting
            }

            NetworkType.KCP.type -> {
                val kcpSetting = OutboundBean.StreamSettingsBean.KcpSettingsBean()
                profileItem.kcpMtu?.let { kcpSetting.mtu = it }
                profileItem.kcpTti?.let { kcpSetting.tti = it }
                streamSettings.kcpSettings = kcpSetting
                val udpMaskList =
                    mutableListOf<OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean>()
                if (seed.isNullOrEmpty()) {
                    udpMaskList.add(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                            type = "mkcp-legacy"
                        )
                    )
                } else {
                    udpMaskList.add(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                            type = "mkcp-legacy",
                            settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                                value = seed
                            )
                        )
                    )
                }
                if (!headerType.isNullOrEmpty() && headerType != "none") {
                    val kcpHeaderType = when {
                        headerType == "wechat-video" -> "wechat"
                        else -> headerType
                    }
                    udpMaskList.add(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                            type = "mkcp-legacy",
                            settings =
                                OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                                    header = kcpHeaderType,
                                    value = if (headerType == "dns" && !host.isNullOrEmpty()) {
                                        host
                                    } else {
                                        null
                                    }
                                )
                        )
                    )
                }
                streamSettings.finalmask = OutboundBean.StreamSettingsBean.FinalMaskBean(
                    udp = udpMaskList.toList()
                )
            }

            NetworkType.WS.type -> {
                val wssetting = OutboundBean.StreamSettingsBean.WsSettingsBean()
                wssetting.host = host.orEmpty()
                sni = host
                wssetting.path = path ?: "/"
                streamSettings.wsSettings = wssetting
            }

            NetworkType.HTTP_UPGRADE.type -> {
                val httpupgradeSetting = OutboundBean.StreamSettingsBean.HttpupgradeSettingsBean()
                httpupgradeSetting.host = host.orEmpty()
                sni = host
                httpupgradeSetting.path = path ?: "/"
                streamSettings.httpupgradeSettings = httpupgradeSetting
            }

            NetworkType.XHTTP.type -> {
                val xhttpSetting = OutboundBean.StreamSettingsBean.XhttpSettingsBean()
                xhttpSetting.host = host.orEmpty()
                sni = host
                xhttpSetting.path = path ?: "/"
                xhttpSetting.mode = xhttpMode
                xhttpSetting.extra = JsonUtil.parseString(xhttpExtra)
                streamSettings.xhttpSettings = xhttpSetting
            }

            NetworkType.H2.type, NetworkType.HTTP.type -> {
                streamSettings.network = NetworkType.H2.type
                val h2Setting = OutboundBean.StreamSettingsBean.HttpSettingsBean()
                h2Setting.host = host.orEmpty().split(",").map { it.trim() }.filter { it.isNotEmpty() }
                sni = h2Setting.host.getOrNull(0)
                h2Setting.path = path ?: "/"
                streamSettings.httpSettings = h2Setting
            }

//                    "quic" -> {
//                        val quicsetting = QuicSettingBean()
//                        quicsetting.security = quicSecurity ?: "none"
//                        quicsetting.key = key.orEmpty()
//                        quicsetting.header.type = headerType ?: "none"
//                        quicSettings = quicsetting
//                    }

            NetworkType.GRPC.type -> {
                val grpcSetting = OutboundBean.StreamSettingsBean.GrpcSettingsBean()
                grpcSetting.multiMode = mode == "multi"
                grpcSetting.serviceName = serviceName.orEmpty()
                grpcSetting.authority = authority.orEmpty()
                grpcSetting.idle_timeout = 60
                grpcSetting.health_check_timeout = 20
                sni = authority
                streamSettings.grpcSettings = grpcSetting
            }

            NetworkType.HYSTERIA.type -> {
                val hysteriaSetting = OutboundBean.StreamSettingsBean.HysteriaSettingsBean(
                    version = 2,
                    auth = profileItem.password.orEmpty(),
                )
                val brutalDown = profileItem.bandwidthDown?.nullIfBlank() ?: com.v2ray.ang.shield.ShieldSpeedPolicy.DOWNLOAD_BANDWIDTH
                val brutalUp = profileItem.bandwidthUp?.nullIfBlank() ?: com.v2ray.ang.shield.ShieldSpeedPolicy.UPLOAD_BANDWIDTH
                val quicParams = OutboundBean.StreamSettingsBean.FinalMaskBean.QuicParamsBean(
                    brutalUp = brutalUp,
                    brutalDown = brutalDown,
                )
                quicParams.congestion = "brutal"
                val hyUdpFinalmasks = mutableListOf<OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean>()
                if (profileItem.obfsPassword.isNotNullEmpty() && !profileItem.obfs.equals("none", ignoreCase = true)) {
                    val isGecko = profileItem.isGeckoObfs()
                    val packetSize = if (isGecko) {
                        val min = profileItem.minPacketSize?.toIntOrNull() ?: 512
                        val max = profileItem.maxPacketSize?.toIntOrNull() ?: 1200
                        "$min-$max"
                    } else {
                        null
                    }
                    hyUdpFinalmasks.add(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                            type = "salamander",
                            settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                                password = profileItem.obfsPassword,
                                packetSize = packetSize
                            )
                        )
                    )
                }
                if (profileItem.portHopping.isNotNullEmpty()) {
                    val rawInterval = profileItem.portHoppingInterval?.trim().nullIfBlank()
                    val interval = if (rawInterval == null) {
                        "30"
                    } else {
                        val singleValue = rawInterval.toIntOrNull()
                        if (singleValue != null) {
                            if (singleValue < 5) {
                                "30"
                            } else {
                                rawInterval
                            }
                        } else {
                            val parts = rawInterval.split('-')
                            if (parts.size == 2) {
                                val start = parts[0].trim().toIntOrNull()
                                val end = parts[1].trim().toIntOrNull()
                                if (start != null && end != null) {
                                    val minStart = maxOf(5, start)
                                    val minEnd = maxOf(minStart, end)
                                    "$minStart-$minEnd"
                                } else {
                                    "30"
                                }
                            } else {
                                "30"
                            }
                        }
                    }
                    hyUdpFinalmasks.add(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                            type = "udphop",
                            settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                                mode = "intervallocal,intervalremote",
                                interval = interval,
                                remotePorts = profileItem.portHopping,
                            )
                        )
                    )
                }
                val finalmask = OutboundBean.StreamSettingsBean.FinalMaskBean(
                    udp = hyUdpFinalmasks.toList(),
                    quicParams = quicParams,
                )
                streamSettings.hysteriaSettings = hysteriaSetting
                streamSettings.finalmask = finalmask
            }
        }
        finalMask?.let {
            val parsedFinalMask = JsonUtil.fromJson(it, OutboundBean.StreamSettingsBean.FinalMaskBean::class.java)
            if (parsedFinalMask != null) {
                if (profileItem.configType == EConfigType.HYSTERIA2) {
                    val existingQuic = (streamSettings.finalmask as? OutboundBean.StreamSettingsBean.FinalMaskBean)?.quicParams
                    if (parsedFinalMask.quicParams == null && existingQuic != null) {
                        parsedFinalMask.quicParams = existingQuic
                    }
                }
                streamSettings.finalmask = parsedFinalMask
            } else {
                LogUtil.w("V2rayConfigManager", "Invalid finalMask JSON, keeping previously generated finalmask")
            }
        }
        return sni
    }

    /**
     * Configures TLS or REALITY security settings for an outbound connection.
     *
     * Sets up security-related parameters like certificates, fingerprints, and SNI.
     *
     * @param streamSettings The stream settings to configure
     * @param profileItem The profile containing security configuration
     * @param sniExt An external SNI value to use if the profile doesn't specify one
     */
    fun populateTlsSettings(streamSettings: OutboundBean.StreamSettingsBean, profileItem: ProfileItem, sniExt: String?) {
        val streamSecurity = profileItem.security.orEmpty()
        val allowInsecure = profileItem.insecure == true && profileItem.pinnedCA256.isNullOrEmpty()
        val sni = if (profileItem.sni.isNullOrEmpty()) {
            when {
                sniExt.isNotNullEmpty() && Utils.isDomainName(sniExt) -> sniExt
                profileItem.server.isNotNullEmpty() && Utils.isDomainName(profileItem.server) -> profileItem.server
                else -> sniExt
            }
        } else {
            profileItem.sni
        }

        streamSettings.security = streamSecurity.nullIfBlank()
        if (streamSettings.security == null) return
        val masking = runCatching { com.v2ray.ang.shield.ShieldMasking.resolve() }
            .getOrNull()
        val fingerprint = profileItem.fingerPrint.nullIfBlank() ?: masking?.defaultFingerprint
        val tlsSetting = OutboundBean.StreamSettingsBean.TlsSettingsBean(
            allowInsecure = allowInsecure,
            serverName = sni.nullIfBlank(),
            fingerprint = fingerprint,
            alpn = profileItem.alpn?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() }.takeIf { !it.isNullOrEmpty() },
            echConfigList = profileItem.echConfigList.nullIfBlank(),
            verifyPeerCertByName = profileItem.verifyPeerCertByName.nullIfBlank(),
            pinnedPeerCertSha256 = profileItem.pinnedCA256.nullIfBlank(),
            publicKey = profileItem.publicKey.nullIfBlank(),
            shortId = profileItem.shortId.nullIfBlank(),
            spiderX = profileItem.spiderX.nullIfBlank(),
            mldsa65Verify = profileItem.mldsa65Verify.nullIfBlank(),
        )
        if (streamSettings.security == AppConfig.TLS) {
            streamSettings.tlsSettings = tlsSetting
            streamSettings.realitySettings = null
        } else if (streamSettings.security == AppConfig.REALITY) {
            streamSettings.tlsSettings = null
            streamSettings.realitySettings = tlsSetting
        }

        if (profileItem.finalMask.isNullOrEmpty()) {
            updateOutboundFragment(streamSettings)
        }
    }

    /**
     * Updates the outbound with fragment settings for traffic optimization.
     *
     * Configures packet fragmentation for TLS and REALITY protocols if enabled.
     *
     * @param streamSettings The streamSettings object to be modified
     * @return true if fragment configuration was successful, false otherwise
     */
    private fun updateOutboundFragment(streamSettings: OutboundBean.StreamSettingsBean): Boolean {
        try {
            val isTlsLike = streamSettings.security == AppConfig.TLS || streamSettings.security == AppConfig.REALITY
            if (!isTlsLike) {
                return true
            }
            val policy = runCatching { com.v2ray.ang.shield.ShieldMasking.resolve() }
                .getOrDefault(
                    com.v2ray.ang.shield.ShieldMaskingPolicy(
                        fragmentEnabled = true,
                        fragmentPackets = "tlshello",
                        fragmentLength = "10-20",
                        fragmentInterval = "10-20",
                        noiseEnabled = false,
                        noiseDelay = "10-20",
                        noisePacket = "10-20",
                        defaultFingerprint = "chrome",
                    )
                )

            // Global kill-switch still respected; masking mode provides adaptive defaults.
            val fragmentEnabled = MmkvManager.decodeSettingsBool(AppConfig.PREF_FRAGMENT_ENABLED, policy.fragmentEnabled)
            if (!fragmentEnabled) {
                return true
            }
            if (streamSettings.sockopt?.dialerProxy.isNotNullEmpty()) {
                return true
            }

            var packets =
                MmkvManager.decodeSettingsString(AppConfig.PREF_FRAGMENT_PACKETS)
                    ?.takeIf { it.isNotBlank() }
                    ?: policy.fragmentPackets
            if (streamSettings.security == AppConfig.REALITY && packets == "tlshello") {
                packets = "1-3"
            }
            val length = MmkvManager.decodeSettingsString(AppConfig.PREF_FRAGMENT_LENGTH)
                ?.takeIf { it.isNotBlank() } ?: policy.fragmentLength
            val interval = MmkvManager.decodeSettingsString(AppConfig.PREF_FRAGMENT_INTERVAL)
                ?.takeIf { it.isNotBlank() } ?: policy.fragmentInterval
            val maxSplit = MmkvManager.decodeSettingsString(AppConfig.PREF_FRAGMENT_MAXSPLIT)
                ?.takeIf { it.isNotBlank() } ?: "10"

            val fragmentMask = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                type = "fragment",
                settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                    packets = packets,
                    length = length,
                    delay = interval,
                    maxSplit = maxSplit
                )
            )
            val noiseMask = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                type = "noise",
                settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                    noise = listOf(
                        OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean.NoiseMaskBean(
                            rand = if (policy.noiseEnabled) policy.noisePacket else "10-20",
                            delay = if (policy.noiseEnabled) policy.noiseDelay else "10-16",
                        )
                    )
                )
            )

            val finalMaskObj = streamSettings.finalmask?.let { existingFinalMask ->
                JsonUtil.parseString(JsonUtil.toJson(existingFinalMask))
            } ?: JsonObject()

            fun appendMask(scope: String, mask: OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean) {
                val current = finalMaskObj.get(scope)
                if (current != null && current.isJsonArray && current.asJsonArray.size() > 0) {
                    return
                }

                val newArray = JsonArray()
                newArray.add(JsonUtil.parseString(JsonUtil.toJson(mask)))

                if (current != null && current.isJsonArray) {
                    current.asJsonArray.forEach { newArray.add(it) }
                }
                finalMaskObj.add(scope, newArray)
            }

            appendMask("tcp", fragmentMask)
            appendMask("udp", noiseMask)
            // Safe jitter/padding for aggressive mobile nets: add mild TCP noise too.
            if (policy.noiseEnabled) {
                val tcpNoise = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean(
                    type = "noise",
                    settings = OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean(
                        noise = listOf(
                            OutboundBean.StreamSettingsBean.FinalMaskBean.MaskBean.MaskSettingsBean.NoiseMaskBean(
                                rand = policy.noisePacket,
                                delay = policy.noiseDelay,
                            )
                        )
                    )
                )
                appendMask("tcp", tcpNoise)
            }
            streamSettings.finalmask = finalMaskObj
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to update outbound fragment", e)
            return false
        }
        return true
    }

    private fun getServerAddress(profileItem: ProfileItem): String {
        if (Utils.isPureIpAddress(profileItem.server.orEmpty())) {
            return profileItem.server.orEmpty()
        }

        val domain = HttpUtil.toIdnDomain(profileItem.server.orEmpty())
        if (MmkvManager.decodeSettingsString(AppConfig.PREF_OUTBOUND_DOMAIN_RESOLVE_METHOD, AppConfig.DEFAULT_OUTBOUND_DOMAIN_RESOLVE_METHOD) != "2") {
            return domain
        }
        //Resolve and replace domain
        val resolvedIps = HttpUtil.resolveHostToIP(domain, MmkvManager.decodeSettingsBool(AppConfig.PREF_PREFER_IPV6))
        if (resolvedIps.isNullOrEmpty()) {
            return domain
        }
        return resolvedIps.first()
    }

    fun updateOutboundFinalMask(streamSettings: OutboundBean.StreamSettingsBean, profileItem: ProfileItem) {
        val finalMask = profileItem.finalMask
        finalMask?.let {
            val parsedFinalMask = JsonUtil.fromJson(it, OutboundBean.StreamSettingsBean.FinalMaskBean::class.java)
            if (parsedFinalMask != null) {
                if (profileItem.configType == EConfigType.HYSTERIA2) {
                    val existingQuic = (streamSettings.finalmask as? OutboundBean.StreamSettingsBean.FinalMaskBean)?.quicParams
                    if (parsedFinalMask.quicParams == null && existingQuic != null) {
                        parsedFinalMask.quicParams = existingQuic
                    }
                }
                streamSettings.finalmask = parsedFinalMask
            } else {
                LogUtil.w("V2rayConfigManager", "Invalid finalMask JSON, keeping previously generated finalmask")
            }
        }
    }
}
